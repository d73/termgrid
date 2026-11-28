"""start / stop only the instance identified by its private control token. Never kills by port."""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from backend.config_defaults import configured_port
from backend.instance_lock import InstanceLock
from backend.loopback import listening
from backend.paths import APP_NAME, DATA_LOCK_NAME, ENV_PREFIX, app_root, data_root

OPENER = build_opener(ProxyHandler({}))


def startup_log_details(path: Path, offset: int) -> str:
    """Return only bounded output appended after this launch began."""
    try:
        with path.open('rb') as stream:
            stream.seek(0, 2)
            end = stream.tell()
            if end <= offset:
                return 'No new log output was available for this attempt.'
            start = max(offset, end - 12000)
            stream.seek(start)
            output = stream.read(end - start).decode('utf-8', errors='replace').strip()
    except OSError as exc:
        return f'Could not read log output: {exc}'
    # WebSocket access logs may contain short-lived credentials in query strings.
    output = re.sub(r'([?&](?:ticket|token|key)=)[^\s&"\']+', r'\1[redacted]', output, flags=re.I)
    return ('[Earlier output omitted]\n' if start > offset else '') + (output or 'No new log output was available for this attempt.')


def startup_failure(reason: str, path: Path, offset: int) -> RuntimeError:
    return RuntimeError(f'{reason}\nLog: {path.resolve()}\n\nOutput from this attempt:\n{startup_log_details(path, offset)}')


def control_request(port: int, action: str, force: bool = False) -> bool:
    """True when the listener on `port` is our own managed instance (status) or accepted the stop."""
    try:
        record = json.loads((data_root() / f".{APP_NAME}-control-{port}.json").read_text(encoding="utf-8"))
        token = record["token"]
        selected = os.environ.get("TERMGRID_INSTANCE_CONFIG")
        if selected:
            owned_layout = record.get("layoutPath")
            if (not isinstance(owned_layout, str)
                    or Path(owned_layout).resolve() != Path(selected).resolve()):
                return False
        request = Request(
            f"http://127.0.0.1:{port}/api/control/{action}" + ("?force=true" if force else ""),
            headers={"X-Control-Token": token},
            method="POST" if action == "stop" else "GET",
        )
        with OPENER.open(request, timeout=2) as response:
            result = json.load(response)
        if not isinstance(result, dict):
            return False
        return (
            result.get("ok") is True
            if action == "stop"
            else (result.get("service") == APP_NAME and result.get("managed") is True)
        )
    except (OSError, ValueError, KeyError, TypeError, HTTPError, URLError):
        return False


def instance_available(port: int) -> bool:
    """Reject port or data ownership conflicts before opening an application window."""
    if listening(port):
        if control_request(port, "status"):
            return False
        raise RuntimeError(f"Port {port} is in use by an unrecognized service; nothing was stopped.")
    try:
        lock = InstanceLock(data_root() / DATA_LOCK_NAME)
    except RuntimeError as exc:
        raise RuntimeError(f"TermGrid data directory is already in use: {data_root()}. {exc}") from exc
    lock.close()
    return True


def start(port: int) -> None:
    if not instance_available(port):
        print(f"{APP_NAME} is already running.")
        return
    pythonw = Path(sys.executable).with_name("termgrid-service.exe" if getattr(sys, "frozen", False) else "pythonw.exe")
    if os.name != "nt" or not pythonw.is_file():
        raise RuntimeError(
            f"Required executable not found: {pythonw}. Restore the application files and retry. (E_RUNTIME_MISSING)"
        )
    log_path = data_root() / f"{APP_NAME}.log"
    mode = "wb" if log_path.exists() and log_path.stat().st_size > 2 * 1024 * 1024 else "ab"
    with log_path.open(mode) as log:
        log.seek(0, 2)
        log_offset = log.tell()
        child = subprocess.Popen(
            [str(pythonw)] if getattr(sys, "frozen", False) else [str(pythonw), "-m", "backend.service"],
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
            raise startup_failure(f"{APP_NAME} exited during startup.", log_path, log_offset)
        time.sleep(0.2)
    reason = f"{APP_NAME} did not start in time on port {port}."
    try:
        child.terminate()
        child.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired) as exc:
        reason += f" Could not stop the startup process (PID {child.pid}): {exc}"
    raise startup_failure(reason, log_path, log_offset)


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
                lock = InstanceLock(data_root() / DATA_LOCK_NAME)
            except RuntimeError:
                pass  # The old server is still finishing its cleanup.
            else:
                lock.close()
                print(f"{APP_NAME} stopped.")
                return
        time.sleep(0.2)
    raise RuntimeError(f"{APP_NAME} did not stop in time; no other process was terminated.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("start", "stop"))
    parser.add_argument("--config", type=Path, help="instance configuration to use without opening a browser")
    parser.add_argument("--force", action="store_true", help="allow stopping running panes")
    args = parser.parse_args()
    try:
        if args.force and args.action == "start":
            raise ValueError("--force is available for stop")
        if args.config is not None:
            from backend.launch_entry import apply_config
            apply_config(args.config, os.environ)
        port = configured_port()
        if args.action == "start":
            start(port)
        else:
            stop(port, force=args.force)
        return 0
    except (ValueError, RuntimeError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
