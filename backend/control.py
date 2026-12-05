"""start / stop only the instance identified by its private control token. Never kills by port."""

import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from backend.error_report import format_error
from backend.instance import Profile
from backend.instance_lock import InstanceBusy, InstanceLock, lock_owner, locked
from backend.path_migration import migrate_logs, open_runtime_log
from backend.paths import APP_NAME, DATA_LOCK_NAME, app_root, logs_dir, runtime_log_path, select_layout
from backend.startup_hook import reject_recursive_launch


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


def operation_lock(profile):
    profile.data.mkdir(parents=True, exist_ok=True)
    path = profile.data / ".termgrid-operation.lock"
    deadline = time.monotonic() + profile.startup_timeout
    while True:
        try:
            return InstanceLock(path, {"layoutPath": str(profile.layout)})
        except InstanceBusy:
            if time.monotonic() >= deadline:
                # Use the service's identity if its lifetime lock is already held.
                if locked(profile.lock):
                    profile.find(deadline=deadline)
                raise RuntimeError(
                    f"TermGrid profile {profile.name!r} ({profile.layout}): "
                    f"another operation did not finish within {profile.startup_timeout} seconds."
                ) from None
            time.sleep(0.1)


def start_instance(profile, *, preferred=None):
    current = profile.find()
    if current is not None:
        print(f"{APP_NAME} is already running on port {current.port}.")
        return current
    pythonw = Path(sys.executable).with_name("termgrid-service.exe" if getattr(sys, "frozen", False) else "pythonw.exe")
    if os.name != "nt" or not pythonw.is_file():
        raise RuntimeError(
            f"Required executable not found: {pythonw}. Restore the application files and retry. (E_RUNTIME_MISSING)"
        )
    migrate_logs(profile.root, profile.name)
    log_path = runtime_log_path(profile.root, f"{APP_NAME}.log", profile.name)
    mode = "ab"
    if log_path.parent == logs_dir(profile.root, profile.name):
        try:
            if log_path.stat().st_size > 2 * 1024 * 1024:
                mode = "wb"
        except OSError:
            pass
    with open_runtime_log(log_path, mode) as log:
        log.seek(0, 2)
        log_offset = log.tell()
        env = os.environ | {"TERMGRID_INSTANCE_CONFIG": str(profile.layout)}
        env.pop("TERMGRID_RESTART_PORT", None)
        if preferred is not None:
            env["TERMGRID_RESTART_PORT"] = str(preferred)
        child = subprocess.Popen(
            [str(pythonw)] if getattr(sys, "frozen", False) else [str(pythonw), "-m", "backend.service"],
            cwd=app_root(),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            close_fds=True,
            creationflags=subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS,
        )
    deadline = time.monotonic() + profile.startup_timeout
    try:
        while time.monotonic() < deadline:
            current = profile.find(deadline=deadline)
            if current is not None:
                print(f"{APP_NAME} started: http://127.0.0.1:{current.port}")
                return current
            if child.poll() is not None:
                raise RuntimeError(f"{APP_NAME} exited during startup.")
            time.sleep(0.1)
        raise RuntimeError(
            f"TermGrid profile {profile.name!r} ({profile.layout}) did not start within "
            f"{profile.startup_timeout} seconds."
        )
    except (RuntimeError, OSError) as error:
        reason = str(error)
        if child.poll() is None:
            try:
                child.terminate()
                child.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired) as exc:
                reason += f" Could not stop the startup process (PID {child.pid}): {exc}"
        raise startup_failure(reason, log_path, log_offset) from None


def start(profile):
    lock = operation_lock(profile)
    try:
        return start_instance(profile)
    finally:
        lock.close()


def stop_instance(current, *, force):
    if not current.stop(force=force):
        raise RuntimeError(f"TermGrid instance {current.instance_id} did not accept the stop request.")
    lock = current.record.parent / DATA_LOCK_NAME
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        owner = lock_owner(lock).get("instanceId")
        if not locked(lock) or (owner and owner != current.instance_id):
            print(f"{APP_NAME} stopped.")
            return
        time.sleep(0.1)
    raise RuntimeError(f"TermGrid instance {current.instance_id} did not finish stopping within 30 seconds.")


def stop(profile, force=False):
    lock = operation_lock(profile)
    try:
        current = profile.find(allow_legacy_layout=True)
        if current is None:
            print(f"{APP_NAME} profile {profile.name!r} is not running.")
        else:
            stop_instance(current, force=force)
    finally:
        lock.close()


def restart(profile, force=False):
    lock = operation_lock(profile)
    try:
        current = profile.find(allow_legacy_layout=True)
        if current is not None:
            stop_instance(current, force=force)
        return start_instance(profile, preferred=current.port if current is not None else None)
    finally:
        lock.close()


def main(argv=None) -> int:
    from backend.layout_config import load_layout, load_layout_identity

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("start", "stop", "status", "restart"))
    parser.add_argument("--config", help="instance configuration to use without opening a browser")
    parser.add_argument("--force", action="store_true", help="allow stopping running panes")
    args = parser.parse_args(argv)
    try:
        if args.force and args.action not in ("stop", "restart"):
            raise ValueError("--force is available for stop and restart")
        root = app_root()
        starting = args.action in ("start", "restart")
        selected = args.config or os.environ.get("TERMGRID_LAUNCH_CONFIG")
        if starting:
            reject_recursive_launch()
            migrate_logs(root)
        selected = select_layout(root, selected, base=os.environ.get("TERMGRID_CONFIG_CALLER_DIR"), migrate=starting)
        if starting:
            layout = load_layout(selected, root=root)
            profile = Profile.for_launch(root, layout)
        else:
            path, name = load_layout_identity(selected)
            profile = Profile(root, path, name)
        if args.action == "start":
            start(profile)
        elif args.action == "restart":
            restart(profile, force=args.force)
        elif args.action == "stop":
            stop(profile, force=args.force)
        else:
            current = profile.find(allow_legacy_layout=True)
            if current is None:
                print(f"{APP_NAME} profile {profile.name!r} is not running.")
            else:
                print(f"{APP_NAME} running: http://127.0.0.1:{current.port} ({current.layout})")
        return 0
    except (ValueError, RuntimeError, OSError) as exc:
        print(format_error(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
