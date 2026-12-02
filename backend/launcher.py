"""Start the local server and open an isolated standalone browser window."""

import os
import html
import secrets
import subprocess
import sys
import threading
import winreg
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from backend.control import start
from backend.instance import Profile
from backend.instance_lock import InstanceLock
from backend.path_migration import migrate_logs
from backend.paths import app_root, logs_dir


def chrome_path():
    override = os.environ.get("TERMGRID_BROWSER_PATH")
    if override:
        if Path(override).is_file():
            return override
        raise RuntimeError(f"TERMGRID_BROWSER_PATH does not point to a browser executable: {Path(override).resolve()}")
    key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe"
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, key) as registered:
                executable, _ = winreg.QueryValueEx(registered, None)
            if Path(executable).is_file():
                return executable
        except OSError:
            pass
    raise RuntimeError("Chrome was not found. Install Chrome or set TERMGRID_BROWSER_PATH.")


def open_app(url, profile):
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 3  # SW_SHOWMAXIMIZED: Derek wants the window visible, focused and maximized
    return subprocess.Popen(
        [chrome_path(), f"--app={url}", f"--user-data-dir={profile}", "--no-first-run",
         "--no-default-browser-check", "--disable-background-mode", "--start-maximized"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        startupinfo=startup, creationflags=subprocess.CREATE_NO_WINDOW, close_fds=True,
    )


class StartupWindow:
    """Temporary loopback page; redirect only after the managed server is verified."""
    def __init__(self, target=None):
        self.target = target
        self.path = '/' + secrets.token_urlsafe(24)
        self.state = 'starting'
        self.error = ''
        self.delivered = threading.Event()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path != owner.path:
                    self.send_error(404)
                    return
                state = owner.state
                if state == 'ready':
                    self.send_response(302)
                    self.send_header('Location', owner.target)
                    self.send_header('Cache-Control', 'no-store')
                    self.end_headers()
                else:
                    message = 'Starting TermGrid...' if state == 'starting' else html.escape(owner.error)
                    refresh = '<meta http-equiv="refresh" content="0.5">' if state == 'starting' else ''
                    body = (f'<!doctype html><meta charset="utf-8">{refresh}'
                            f'<title>TermGrid</title><body style="background:#111622;color:#e2e8f0;'
                            f'font:16px sans-serif;padding:2rem;white-space:pre-wrap;overflow-wrap:anywhere">{message}</body>').encode('utf-8')
                    self.send_response(200)
                    self.send_header('Content-Type', 'text/html; charset=utf-8')
                    self.send_header('Cache-Control', 'no-store')
                    self.send_header('Content-Length', str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                if state != 'starting':
                    owner.delivered.set()

            def log_message(self, format, *args):
                pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self):
        return f'http://127.0.0.1:{self.server.server_port}{self.path}'

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


def main(layout):
    from backend.error_report import format_error, report
    stream = None
    old_stdout, old_stderr = sys.stdout, sys.stderr
    lock = None
    splash = None
    window_opened = False
    try:
        profile = Profile(app_root(), layout.path, layout.profile)
        data = profile.data
        data.mkdir(parents=True, exist_ok=True)
        lock = InstanceLock(data / ".termgrid-window.lock")
        # Detect a conflicting or unready profile owner before opening the browser.
        if profile.find() is None:
            migrate_logs(profile.root, profile.name)
        log_dir = logs_dir(profile.root, profile.name)
        log_dir.mkdir(parents=True, exist_ok=True)
        stream = (log_dir / "launcher.log").open("a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = stream
        if sys.stderr is None:
            sys.stderr = stream
        splash = StartupWindow()
        open_app(splash.url, data / "browser-profile")
        window_opened = True
        try:
            instance = start(profile)
        except Exception as exc:
            splash.error = format_error("TermGrid launch failed:", exc)
            splash.state = 'failed'
            splash.delivered.wait(5)
            raise
        splash.target = f"http://127.0.0.1:{instance.port}/"
        splash.state = 'ready'
        splash.delivered.wait(10)
        return 0
    except Exception as exc:
        message = format_error("TermGrid launch failed:", exc)
        if window_opened:
            print(message, file=sys.stderr, flush=True)
        else:
            report(message)
        return 1
    finally:
        if splash:
            splash.close()
        if lock:
            lock.close()
        if stream:
            sys.stdout, sys.stderr = old_stdout, old_stderr
            stream.close()


if __name__ == "__main__":
    from backend.launch_entry import main as launch

    raise SystemExit(launch())
