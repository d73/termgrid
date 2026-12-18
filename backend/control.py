"""start / stop only the instance identified by its private control token. Never kills by port."""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from queue import Full, Queue
from threading import Thread

from backend.error_report import format_error
from backend.instance import Profile
from backend.instance_lock import (
    SERVICE_LOCK_NAME,
    InstanceBusy,
    InstanceLock,
    check_service_available,
    lock_owner,
    locked,
)
from backend.paths import APP_NAME, DATA_LOCK_NAME, app_root, open_runtime_log, runtime_log_path, select_layout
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
    # Never display a partial first line that could begin in the middle of a credential.
    if start > offset:
        output = output.partition("\n")[2]
    output = re.sub(
        r"(?im)\b(authorization|cookie|set-cookie|x-control-token|x-termgrid-token|"
        r"termgrid_bridge_token|[\w-]+_api_key)([ \t]*[:=][ \t]*)[^\r\n]*",
        r"\1\2[redacted]", output,
    )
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


STARTUP_EVENTS = frozenset((b'sync:started', b'sync:passed', b'sync:failed', b'sync:timeout', b'service:started'))
SYNC_RECORD_LIMIT = 32


def read_startup_events(stream, report):
    """Read bounded frames from this launch's private pipe, never from the logs."""
    terminal = False
    with stream:
        while record := stream.readline(SYNC_RECORD_LIMIT + 1):
            if not record.endswith(b'\n'):
                while fragment := stream.readline(SYNC_RECORD_LIMIT + 1):
                    if fragment.endswith(b'\n'):
                        break
                continue
            event = record[:-1]
            if len(record) <= SYNC_RECORD_LIMIT and event in STARTUP_EVENTS:
                phase, outcome = event.decode('ascii').split(':')
                report(phase, outcome)
                terminal |= event in (b'sync:failed', b'sync:timeout', b'service:started')
    if not terminal:
        report('status', 'unavailable')


def open_progress_input():
    """Detach the private write-only stdin slot before starting any other child."""
    if os.name != 'nt':
        return None
    import ctypes
    import msvcrt
    from ctypes import wintypes
    try:
        fd = 0
        handle = msvcrt.get_osfhandle(fd)
        if handle in (-1, -2):
            return None
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.GetFileType.argtypes = (wintypes.HANDLE,)
        kernel.PeekNamedPipe.argtypes = (wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
                                         wintypes.LPVOID, wintypes.LPVOID, wintypes.LPVOID)
        if kernel.GetFileType(handle) != 3:  # FILE_TYPE_PIPE
            return None
        if kernel.PeekNamedPipe(handle, None, 0, None, None, None) or ctypes.get_last_error() != 5:
            return None  # Readable stdin is an ordinary caller, not the progress channel.
        os.set_handle_inheritable(handle, False)
        writer = os.dup(fd)
        try:
            os.set_handle_inheritable(msvcrt.get_osfhandle(writer), False)
            with open(os.devnull, 'rb') as null:
                os.dup2(null.fileno(), fd, inheritable=False)
            kernel.SetStdHandle.argtypes = (wintypes.DWORD, wintypes.HANDLE)
            if not kernel.SetStdHandle(-10, msvcrt.get_osfhandle(fd)):
                raise ctypes.WinError(ctypes.get_last_error())
        except BaseException:
            os.close(writer)
            raise
    except OSError:
        return None
    return writer


class ServiceStartupEvents:
    def __init__(self):
        writer = open_progress_input()
        self.queue = None
        if writer is not None:
            self.queue = Queue(maxsize=4)
            try:
                Thread(target=self._write, args=(writer, self.queue), daemon=True).start()
            except RuntimeError:
                os.close(writer)
                self.queue = None

    @staticmethod
    def _write(writer, queue):
        try:
            while record := queue.get():
                os.write(writer, record)
        except OSError:
            pass  # Progress reporting must never determine whether startup succeeds.
        finally:
            os.close(writer)

    def _post(self, record):
        if self.queue is not None:
            try:
                self.queue.put_nowait(record)
            except Full:
                pass

    def report(self, phase, outcome):
        record = f'{phase}:{outcome}'.encode('ascii')
        if record in STARTUP_EVENTS:
            self._post(record + b'\n')

    def close(self):
        self._post(None)


def spawn_service(pythonw, env, log, on_startup_event):
    def spawn(stdin, startupinfo=None):
        return subprocess.Popen(
            [str(pythonw)] if getattr(sys, 'frozen', False) else [str(pythonw), '-m', 'backend.service'],
            cwd=app_root(), env=env, stdin=stdin, stdout=log, stderr=log, close_fds=True,
            startupinfo=startupinfo,
            creationflags=subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS,
        )

    if on_startup_event is None:
        return spawn(subprocess.DEVNULL)
    try:
        reader, writer = os.pipe()
    except OSError:
        on_startup_event('status', 'unavailable')
        return spawn(subprocess.DEVNULL)
    with os.fdopen(writer, 'wb') as stdin:
        stream = os.fdopen(reader, 'rb')
        try:
            Thread(target=read_startup_events, args=(stream, on_startup_event), daemon=True).start()
        except RuntimeError:
            stream.close()
            on_startup_event('status', 'unavailable')
            return spawn(subprocess.DEVNULL)
        # Popen builds the explicit Windows handle list from these three standard
        # handles. The two output handles continue to point to the private log.
        startup = subprocess.STARTUPINFO(lpAttributeList={'handle_list': []})
        return spawn(stdin, startup)


def start_instance(profile, *, preferred=None, on_startup_event=None, project=None):
    current = profile.find()
    if current is not None:
        if project is not None:
            raise RuntimeError("Stop the running team before selecting a project.")
        print(f"{APP_NAME} is already running on port {current.port}.")
        return current
    check_service_available(profile.root)
    pythonw = Path(sys.executable).with_name("termgrid-service.exe" if getattr(sys, "frozen", False) else "pythonw.exe")
    if os.name != "nt" or not pythonw.is_file():
        raise RuntimeError(
            f"Required executable not found: {pythonw}. Restore the application files and retry. (E_RUNTIME_MISSING)"
        )
    log_path = runtime_log_path(profile.root, f"{APP_NAME}.log", profile.name)
    mode = "ab"
    try:
        if log_path.stat().st_size > 2 * 1024 * 1024:
            mode = "wb"
    except OSError:
        pass
    with open_runtime_log(log_path, mode) as log:
        log.seek(0, 2)
        log_offset = log.tell()
        env = os.environ | {"TERMGRID_INSTANCE_CONFIG": str(profile.layout)}
        env.pop("TERMGRID_PROJECT", None)
        if project is not None:
            env["TERMGRID_PROJECT"] = json.dumps(project, ensure_ascii=False)
        env.pop("TERMGRID_RESTART_PORT", None)
        if preferred is not None:
            env["TERMGRID_RESTART_PORT"] = str(preferred)
        child = spawn_service(pythonw, env, log, on_startup_event)
    deadline = time.monotonic() + profile.startup_timeout
    try:
        while time.monotonic() < deadline:
            current = profile.find(deadline=deadline)
            if current is not None:
                # A detached service outlives a short-lived launcher. Long-lived callers
                # must retain and reap the Popen handle once that service exits.
                Thread(target=child.wait, name="termgrid-service-wait", daemon=True).start()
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


def start(profile, *, on_startup_event=None, project=None):
    lock = operation_lock(profile)
    try:
        if project is not None:
            return start_instance(profile, project=project)
        if on_startup_event is None:
            return start_instance(profile)
        return start_instance(profile, on_startup_event=on_startup_event)
    finally:
        lock.close()


def stop_instance(current, *, force, reviewed=None, restarting=False):
    options: dict = {"reviewed": reviewed} if reviewed is not None else {}
    if restarting:
        options["restarting"] = True
    if not current.stop(force=force, **options):
        raise RuntimeError(f"TermGrid instance {current.instance_id} did not accept the stop request.")
    lock = current.record.parent / DATA_LOCK_NAME
    service = lock.parent.parent / SERVICE_LOCK_NAME
    pid = lock_owner(service).get("pid")
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        owner = lock_owner(lock).get("instanceId")
        profile_done = not locked(lock) or (owner and owner != current.instance_id)
        if profile_done and (not pid or not locked(service) or lock_owner(service).get("pid") != pid):
            print(f"{APP_NAME} stopped.")
            return
        time.sleep(0.1)
    raise RuntimeError(f"TermGrid instance {current.instance_id} did not finish stopping within 30 seconds.")


def stop(profile, force=False):
    lock = operation_lock(profile)
    try:
        current = profile.find()
        if current is None:
            print(f"{APP_NAME} profile {profile.name!r} is not running.")
        else:
            stop_instance(current, force=force)
    finally:
        lock.close()


def restart(profile, force=False):
    lock = operation_lock(profile)
    try:
        current = profile.find()
        if current is not None:
            stop_instance(current, force=force, restarting=True)
        return start_instance(profile, preferred=current.port if current is not None else None)
    finally:
        lock.close()


def main(argv=None) -> int:
    from backend.layout_config import load_layout, load_layout_identity
    from backend.team_activation import validate_profile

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
        selected = select_layout(root, selected, base=os.environ.get("TERMGRID_CONFIG_CALLER_DIR"))
        if starting:
            layout = load_layout(selected, root=root, allow_missing_workspaces=True)
            validate_profile(root, layout)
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
            current = profile.find()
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
