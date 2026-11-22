"""Start the local server and open an isolated standalone browser window."""

import os
import subprocess
import sys
import winreg
from pathlib import Path

from termgrid.control import start
from termgrid.instance_lock import InstanceLock
from termgrid.paths import data_root
from termgrid.service import PORT


def chrome_path():
    override = os.environ.get("TERMGRID_BROWSER_PATH")
    if override:
        if Path(override).is_file():
            return override
        raise RuntimeError("TERMGRID_BROWSER_PATH does not point to a browser executable.")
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


def main():
    data = data_root()
    stream = (data / "launcher.log").open("a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream
    lock = None
    try:
        lock = InstanceLock(data / f".termgrid-window-{PORT}.lock")
        start(PORT)
        open_app(f"http://127.0.0.1:{PORT}/", data / "browser-profile")
        return 0
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"termgrid launch failed: {exc}", file=sys.stderr, flush=True)
        return 1
    finally:
        if lock:
            lock.close()
        stream.close()


if __name__ == "__main__":
    raise SystemExit(main())
