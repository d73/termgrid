"""Start the local server and open an isolated WebView2 window."""

import _winapi
import ctypes
import json
import os
import re
import secrets
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from backend.control import start
from backend.instance import Profile
from backend.instance_lock import InstanceLock, check_service_available
from backend.paths import app_root, open_runtime_log, runtime_log_path, static_root


PICKER_CONTEXT = "TERMGRID_PICKER_WINDOW"
PICKER_MESSAGE = "TermGrid.Startup.SplashDisplayed.v1"
PICKER_TITLE = "Launch TermGrid + aiChat"
STARTUP_STEPS = {
    'rules': frozenset(('passed',)),
    'chatroom': frozenset(('passed',)),
    'sync': frozenset(('started', 'passed', 'failed', 'timeout')),
    'service': frozenset(('started', 'passed')),
    'status': frozenset(('unavailable',)),
}


def picker_notifier(context):
    """A display hint only: nothing waits for, or trusts, the window message."""
    from ctypes import wintypes

    match = re.fullmatch(r"([1-9][0-9]{0,9}):([1-9][0-9]{0,19})", context or '')
    if match is None:
        return None
    pid, hwnd = map(int, match.groups())
    if pid > 0xffffffff or hwnd >= 1 << (8 * ctypes.sizeof(wintypes.HWND)):
        return None
    user = ctypes.WinDLL("user32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    user.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    user.GetClassNameW.argtypes = user.GetWindowTextW.argtypes
    user.RegisterWindowMessageW.argtypes = (wintypes.LPCWSTR,)
    user.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                 ctypes.POINTER(wintypes.DWORD))
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)

    def current_picker(native):
        owner = wintypes.DWORD()
        title = ctypes.create_unicode_buffer(96)
        window_class = ctypes.create_unicode_buffer(96)
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value != pid or not user.GetWindowTextW(hwnd, title, len(title)):
            return False
        if not user.GetClassNameW(hwnd, window_class, len(window_class)):
            return False
        if native:
            return title.value == "Launch DTU" and window_class.value.startswith("WindowsForms10.Window.")
        return title.value == PICKER_TITLE and window_class.value == "AutoHotkeyGUI"

    process = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not process:
        return None
    try:
        image = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(image))
        if not kernel.QueryFullProcessImageNameW(process, 0, image, ctypes.byref(size)):
            return None
        native = Path(image.value).name.lower() == "dtu.exe"
        if not current_picker(native):
            return None
        if not native and not re.fullmatch(r"autohotkey(?:ux|a32|u32|u64|32|64)?\.exe", Path(image.value).name, re.I):
            return None
    finally:
        kernel.CloseHandle(process)

    def notify():
        message = user.RegisterWindowMessageW(PICKER_MESSAGE)
        if message and current_picker(native):
            user.PostMessageW(hwnd, message, 0, 0)

    return notify


class StartupWindow:
    """Read-only loopback splash for one launch, followed by same-window navigation."""

    def __init__(self, profile='default', *, notify_picker=None, sync_expected=False):
        self.attempt = secrets.token_urlsafe(24)
        self.path = '/' + self.attempt + '/'
        self.profile = profile
        self.state = 'starting'
        self.target = None
        self.sync_expected = sync_expected
        self.events = []
        self.stages = {}
        self.lock = threading.Lock()
        self.displayed = False
        self.delivered = threading.Event()
        self.notify_picker = notify_picker
        if notify_picker is not None:
            self._append('rules', 'passed')
            self._append('chatroom', 'passed')
        assets = {}
        root = static_root(app_root(), os.environ)
        for name, kind in (('', 'text/html'), ('startup.js', 'text/javascript'), ('startup.css', 'text/css')):
            assets[name] = (kind + '; charset=utf-8', (root / (name or 'startup.html')).read_bytes())
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.headers.get('Host') != f'127.0.0.1:{owner.server.server_port}':
                    self.send_error(403)
                    return
                resource = self.path.removeprefix(owner.path) if self.path.startswith(owner.path) else None
                if resource == 'snapshot':
                    snapshot = owner.snapshot()
                    self.respond('application/json', json.dumps(snapshot).encode('utf-8'))
                    owner.display()
                    if snapshot['state'] != 'starting':
                        owner.delivered.set()
                elif resource in assets:
                    self.respond(*assets[resource])
                else:
                    self.send_error(404)

            def respond(self, kind, body):
                self.send_response(200)
                self.send_header('Content-Type', kind)
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Content-Security-Policy',
                                 "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
                self.send_header('Referrer-Policy', 'no-referrer')
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format, *args):
                pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self):
        return f'http://127.0.0.1:{self.server.server_port}{self.path}'

    def _append(self, stage, outcome):
        event = {'stage': stage, 'outcome': outcome, 'sequence': len(self.events) + 1}
        self.events.append(event)
        self.stages[stage] = outcome

    def report(self, attempt, stage, outcome):
        with self.lock:
            if (self.state != 'starting' or attempt != self.attempt
                    or stage not in ('sync', 'service', 'status') or outcome not in STARTUP_STEPS[stage]):
                return False
            previous = self.stages.get(stage)
            if (previous, outcome) not in ((None, 'started'), (None, 'unavailable'), ('started', 'passed'),
                                          ('started', 'failed'), ('started', 'timeout')):
                return False
            if stage == 'service' and self.sync_expected and self.stages.get('sync') != 'passed':
                return False
            self._append(stage, outcome)
            return True

    def ready(self, port):
        with self.lock:
            if self.stages.get('service') == 'started':
                self._append('service', 'passed')
            self.target = f'http://127.0.0.1:{port}/'
            self.state = 'ready'

    def failed(self):
        with self.lock:
            self.state = 'failed'

    def snapshot(self):
        with self.lock:
            return {'profile': self.profile, 'state': self.state, 'events': self.events[:],
                    'target': self.target, 'syncStatusUnavailable': self.sync_expected
                    and self.state == 'failed' and self.stages.get('sync') not in ('failed', 'timeout', 'passed')}

    def display(self):
        with self.lock:
            if self.displayed:
                return
            self.displayed = True
        if self.notify_picker is not None:
            self.notify_picker()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


def desktop_executable(root):
    version = os.environ.pop("DTU_DESKTOP_VERSION", None)
    if version and re.fullmatch(r"[A-F0-9]{24}", version):
        executable = root / "desktop" / "bin" / "versions" / version / "TermGrid.exe"
        if executable.is_file():
            return executable
        raise RuntimeError("The selected DTU desktop build is missing. Reopen DTU.")
    for mode in ("Release", "Debug"):
        executable = root / "desktop" / "bin" / mode / "net8.0-windows" / "TermGrid.exe"
        if executable.is_file():
            return executable
    raise RuntimeError("WebView2 host missing. Run dotnet build desktop -c Release in the TermGrid folder.")


def open_desktop(executable, port, *, builder=False):
    def spawn(env):
        return subprocess.Popen(
            [str(executable), str(port)] + (["--builder"] if builder else []),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW, close_fds=True, env=env,
        )

    # Only DTU's source-versioned builds guarantee the readiness handshake.
    # Standalone users may still have a pre-handshake Release host installed.
    if builder or Path(executable).parent.parent.name != "versions":
        return spawn(None)
    for attempt in range(2):
        name = "Local\\DTU-window-" + secrets.token_hex(16)
        event = _winapi.CreateEventW(0, True, False, name)
        try:
            child = spawn(os.environ | {"DTU_WINDOW_READY": name})
            # Wait on the exact child and its one-use signal, never a port or window title.
            result = _winapi.WaitForMultipleObjects([event, int(child._handle)], False, 30000)
            if result == 0:
                return child
            if result == _winapi.WAIT_TIMEOUT:
                if _winapi.WaitForSingleObject(event, 0) == 0:
                    return child
                child.terminate()
                child.wait(timeout=5)
        except OSError:
            if attempt:
                raise
        finally:
            _winapi.CloseHandle(event)
    raise RuntimeError("The workspace server started but its window could not open.")


def report_endpoint(instance):
    target = os.environ.get("DTU_GRID_REPORT")
    if target:
        from backend.state_io import write_text
        status = instance.request("status")
        write_text(Path(target), json.dumps({key: status[key] for key in ("pid", "port", "chatPort")}))


def main(layout):
    from backend.error_report import format_error, report
    stream = None
    old_stdout, old_stderr = sys.stdout, sys.stderr
    lock = None
    picker = picker_notifier(os.environ.pop(PICKER_CONTEXT, None))
    try:
        project = json.loads(os.environ.pop("DTU_DEPLOY_PROJECT", "null"))
        options = {"project": project} if project is not None else {}
        profile = Profile.for_launch(app_root(), layout)
        data = profile.data
        data.mkdir(parents=True, exist_ok=True)
        lock = InstanceLock(data / ".termgrid-window.lock")
        # Detect a conflicting or unready profile owner before opening the browser.
        if profile.find() is None:
            check_service_available(profile.root)
        log_path = runtime_log_path(profile.root, "launcher.log", profile.name)
        stream = open_runtime_log(log_path, encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = stream
        if sys.stderr is None:
            sys.stderr = stream
        desktop = desktop_executable(profile.root)
        instance = start(profile, **options)
        open_desktop(desktop, instance.port)
        try:
            report_endpoint(instance)
        except (OSError, ValueError, KeyError, RuntimeError) as exc:
            # The window is already running. Registration cannot justify a second launch.
            target = os.environ.get("DTU_GRID_REPORT")
            if not target:
                raise
            from backend.state_io import write_text
            write_text(Path(target), json.dumps({"registrationUnavailable": True}))
            print(f"Endpoint registration unavailable: {exc}", file=stream)
        if picker:
            picker()
        return 0
    except Exception as exc:
        message = format_error("TermGrid launch failed:", exc)
        report(message)
        return 1
    finally:
        if lock:
            lock.close()
        if stream:
            sys.stdout, sys.stderr = old_stdout, old_stderr
            stream.close()


if __name__ == "__main__":
    from backend.launch_entry import main as launch

    raise SystemExit(launch())
