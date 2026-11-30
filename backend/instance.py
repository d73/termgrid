"""Discover profile ownership through the local control record and live server."""

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from backend.instance_lock import lock_owner, locked
from backend.paths import DATA_LOCK_NAME, profile_data_dir

START_TIMEOUT = 15
CONTROL_FILE = re.compile(r"\.termgrid-control-([1-9][0-9]{0,4})\.json")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


OPENER = build_opener(ProxyHandler({}), NoRedirect())


@dataclass(frozen=True)
class Profile:
    root: Path
    layout: Path
    name: str

    @property
    def data(self):
        return profile_data_dir(self.root, self.name)

    @property
    def lock(self):
        return self.data / DATA_LOCK_NAME

    def find(self, *, deadline=None):
        if deadline is None:
            deadline = time.monotonic() + START_TIMEOUT
        while locked(self.lock):
            for instance in live_records(self.data, deadline):
                if instance.layout != self.layout:
                    raise RuntimeError(
                        f"TermGrid profile {self.name!r} is in use by layout {instance.layout}. "
                        f"Selected layout: {self.layout}."
                    )
                return instance
            if time.monotonic() >= deadline:
                owner = lock_owner(self.lock)
                holder = owner.get("layoutPath", "unavailable")
                instance_id = owner.get("instanceId", "unavailable")
                raise RuntimeError(
                    f"TermGrid profile {self.name!r} ({self.layout}) did not become ready within "
                    f"{START_TIMEOUT} seconds. Lock holder layout: {holder}. Instance ID: {instance_id}."
                )
            time.sleep(0.1)
        return None

    def legacy_generic(self):
        if self.data.name != "default" or self.layout != self.root / "default.jsonc":
            return None
        data = profile_data_dir(self.root, "generic")
        if not locked(data / DATA_LOCK_NAME):
            return None
        layouts = {self.root / "generic.json", self.root / "generic.jsonc"}
        return next((item for item in live_records(data, time.monotonic() + 2, layouts=layouts)), None)

    def reject_legacy_generic(self):
        previous = self.legacy_generic()
        if previous is not None:
            raise RuntimeError(
                f"Legacy TermGrid Generic layout {previous.layout} is running on port {previous.port} "
                f"with data at {previous.record.parent}. Stop it with "
                f"'python -m backend.control stop --config \"{self.layout}\"' before starting {self.layout}."
            )


@dataclass(frozen=True)
class Instance:
    record: Path
    port: int
    layout: Path
    instance_id: str
    token: str = field(repr=False)

    def request(self, action, *, force=False, timeout=2):
        suffix = "?force=true" if force else ""
        request = Request(
            f"http://127.0.0.1:{self.port}/api/control/{action}{suffix}",
            headers={"X-Control-Token": self.token},
            method="POST" if action == "stop" else "GET",
        )
        with OPENER.open(request, timeout=timeout) as response:
            result = json.loads(response.read(8192))
        return result if isinstance(result, dict) else {}

    def is_live(self, timeout):
        try:
            status = self.request("status", timeout=timeout)
            return (
                status.get("service") == "termgrid"
                and status.get("managed") is True
                and status.get("instanceId") == self.instance_id
                and status.get("port", self.port) == self.port
                and status.get("layoutPath", str(self.layout)) == str(self.layout)
            )
        except (OSError, ValueError):
            return False

    def stop(self, *, force):
        try:
            return self.request("stop", force=force).get("ok") is True
        except HTTPError as error:
            if error.code == 409:
                raise RuntimeError("Stop was refused. Running panes require --force; nothing was stopped.") from None
            raise


def control_files(data):
    return sorted(path for path in data.glob(".termgrid-control-*.json") if CONTROL_FILE.fullmatch(path.name))


def live_records(data, deadline, *, layouts=None):
    for path in control_files(data):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        try:
            port = int(CONTROL_FILE.fullmatch(path.name)[1])
            if port > 65535:
                continue
            with path.open("rb") as stream:
                record = json.loads(stream.read(8192))
            layout = Path(record["layoutPath"])
            if not layout.is_absolute():
                continue
            layout = layout.resolve(strict=False)
            if layouts is not None and layout not in layouts:
                continue
            token, instance_id = record["token"], record["instanceId"]
            if (not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", token)
                    or not isinstance(instance_id, str) or not re.fullmatch(r"[0-9a-f]{32}", instance_id)
                    or record.get("port", port) != port):
                continue
        except (OSError, ValueError, KeyError, TypeError):
            continue
        instance = Instance(path, port, layout, instance_id, token)
        if instance.is_live(min(remaining, 0.5)):
            yield instance
