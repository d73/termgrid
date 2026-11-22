"""start / stop only the instance identified by its private control token. Never kills by port."""

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from termgrid.instance_lock import InstanceLock
from termgrid.paths import APP_NAME, ENV_PREFIX, app_root, data_root
from termgrid.service import PORT as DEFAULT_PORT

OPENER = build_opener(ProxyHandler({}))


def listening(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def control_request(port: int, action: str, force: bool = False) -> bool:
    """True when the listener on `port` is our own managed instance (status) or accepted the stop."""
    try:
        token = json.loads((data_root() / f".{APP_NAME}-control-{port}.json").read_text(encoding="utf-8"))["token"]
        request = Request(
            f"http://127.0.0.1:{port}/api/control/{action}" + ("?force=true" if force else ""),
            headers={"X-Control-Token": token},
            method="POST" if action == "stop" else "GET",
        )
        with OPENER.open(request, timeout=2) as response:
            result = json.load(response)
        return (
            result.get("ok") is True
            if action == "stop"
            else (result.get("service") == APP_NAME and result.get("managed") is True)
        )
    except (OSError, ValueError, KeyError, TypeError, HTTPError, URLError):
        return False


def start(port: int) -> None:
    if listening(port):
        if control_request(port, "status"):
            print(f"{APP_NAME} is already running.")
            return
        raise RuntimeError(f"Port {port} is in use by an unrecognized service; nothing was stopped.")
    pythonw = Path(sys.executable).with_name("termgrid-service.exe" if getattr(sys, "frozen", False) else "pythonw.exe")
    if os.name != "nt" or not pythonw.is_file():
        raise RuntimeError(
            f"Required executable not found: {pythonw}. Restore the application files and retry. (E_RUNTIME_MISSING)"
        )
    log_path = data_root() / f"{APP_NAME}.log"
    mode = "wb" if log_path.exists() and log_path.stat().st_size > 2 * 1024 * 1024 else "ab"
    with log_path.open(mode) as log:
        child = subprocess.Popen(
            [str(pythonw)] if getattr(sys, "frozen", False) else [str(pythonw), "-m", "termgrid.service"],
            cwd=app_root(),
            env={**os.environ, f"{ENV_PREFIX}_PORT": str(port), f"{ENV_PREFIX}_BACKGROUND": "1"},
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            close_fds=True,
            creationflags=subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS,
        )
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if control_request(port, "status"):
            print(f"{APP_NAME} started: http://127.0.0.1:{port}")
            return
        if child.poll() is not None:
            raise RuntimeError(f"{APP_NAME} exited during startup. Check {log_path}.")
        time.sleep(0.2)
    raise RuntimeError(
        f"{APP_NAME} did not start. Check the log at {data_root() / f'{APP_NAME}.log'} and that port {port} is free."
    )


def stop(port: int, force: bool = False) -> None:
    if not listening(port):
        print(f"{APP_NAME} is not running on this port.")
        return
    if not control_request(port, "status"):
        raise RuntimeError(f"Port {port} is not a recognized {APP_NAME} instance; nothing was stopped.")
    if not control_request(port, "stop", force):
        raise RuntimeError("Stop was refused. Running panes require --force; nothing was stopped.")
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if not listening(port):
            try:
                lock = InstanceLock(data_root() / f".{APP_NAME}-instance-{port}.lock")
            except RuntimeError:
                pass  # The old server is still finishing its cleanup.
            else:
                lock.close()
                print(f"{APP_NAME} stopped.")
                return
        time.sleep(0.2)
    raise RuntimeError(f"{APP_NAME} did not stop in time; no other process was terminated.")


def main() -> int:
    try:
        if (
            len(sys.argv) not in (2, 3)
            or sys.argv[1] not in {"start", "stop"}
            or (len(sys.argv) == 3 and (sys.argv[1] != "stop" or sys.argv[2] != "--force"))
        ):
            raise ValueError("Use start or stop [--force]")
        port = int(os.environ.get(f"{ENV_PREFIX}_PORT", DEFAULT_PORT))
        if sys.argv[1] == "start":
            start(port)
        else:
            stop(port, force=len(sys.argv) == 3)
        return 0
    except (ValueError, RuntimeError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
