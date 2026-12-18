"""Discover profile ownership through the local control record and live server."""

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from backend.instance_lock import lock_owner, locked
from backend.paths import DATA_LOCK_NAME, DEFAULT_LAYOUT, PERSONAL_DEFAULT_LAYOUT, layouts_dir, profile_data_dir
from backend.startup_hook import HOOK_TIMEOUT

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
    startup_timeout: int = START_TIMEOUT

    @classmethod
    def for_launch(cls, root, layout):
        timeout = START_TIMEOUT + HOOK_TIMEOUT if layout.startup_cmd else START_TIMEOUT
        return cls(root, layout.path, layout.profile, timeout)

    @property
    def data(self):
        return profile_data_dir(self.root, self.name)

    @property
    def lock(self):
        return self.data / DATA_LOCK_NAME

    def find(self, *, deadline=None):
        if deadline is None:
            deadline = time.monotonic() + self.startup_timeout
        # A personal copy can be created while the shipped default is running.
        selected = {self.layout}
        if self.name == "default" and self.layout == layouts_dir(self.root) / PERSONAL_DEFAULT_LAYOUT:
            selected.add(self.root / "config" / DEFAULT_LAYOUT)
        # Control a still-running installation from before the runtime directory moved.
        lock = self.lock
        legacy = self.root / "data" / self.data.name / DATA_LOCK_NAME
        if not locked(lock) and locked(legacy):
            lock = legacy
        while locked(lock):
            for instance in live_records(lock.parent, deadline):
                if instance.layout not in selected:
                    raise RuntimeError(
                        f"TermGrid profile {self.name!r} is in use by layout {instance.layout}. "
                        f"Selected layout: {self.layout}."
                    )
                return instance
            if time.monotonic() >= deadline:
                owner = lock_owner(lock)
                holder = owner.get("layoutPath", "unavailable")
                instance_id = owner.get("instanceId", "unavailable")
                raise RuntimeError(
                    f"TermGrid profile {self.name!r} ({self.layout}) did not become ready within "
                    f"the startup deadline. Lock holder layout: {holder}. Instance ID: {instance_id}."
                )
            time.sleep(0.1)
        return None


@dataclass(frozen=True)
class Instance:
    record: Path
    port: int
    layout: Path
    instance_id: str
    token: str = field(repr=False)

    def request(self, action, *, force=False, timeout=2, reviewed=None, restarting=False):
        suffix = "?force=true" if force else ""
        if reviewed is not None:
            if not force or not re.fullmatch("[0-9a-f]{64}", reviewed):
                raise ValueError("Invalid team review.")
            suffix += "&reviewed=" + reviewed
        if restarting:
            suffix += ("&" if suffix else "?") + "restarting=true"
        request = Request(
            f"http://127.0.0.1:{self.port}/api/control/{action}{suffix}",
            headers={"X-Control-Token": self.token},
            method="POST" if action == "stop" else "GET",
        )
        with OPENER.open(request, timeout=timeout) as response:
            result = json.loads(response.read(65536 if action == "team-sessions" else 8192))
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

    def stop(self, *, force, reviewed=None, restarting=False):
        try:
            if restarting:
                result = self.request("stop", force=force, reviewed=reviewed, restarting=True, timeout=10)
                return result.get("ok") is True
            return self.request("stop", force=force, reviewed=reviewed).get("ok") is True
        except HTTPError as error:
            if error.code == 409 and reviewed is not None:
                raise RuntimeError("Sessions changed. Review the running team again.") from None
            if error.code == 409:
                raise RuntimeError("Stop was refused. Running panes require --force; nothing was stopped.") from None
            raise


def control_files(data):
    """Map each recognized control record to the port encoded in its filename."""
    return {path: int(match[1]) for path in sorted(data.glob(".termgrid-control-*.json"))
            if (match := CONTROL_FILE.fullmatch(path.name))}


def live_records(data, deadline):
    for path, port in control_files(data).items():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        try:
            if port > 65535:
                continue
            with path.open("rb") as stream:
                record = json.loads(stream.read(8192))
            layout = Path(record["layoutPath"])
            if not layout.is_absolute():
                continue
            layout = layout.resolve(strict=False)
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
