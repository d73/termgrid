"""Find Chrome and open TermGrid pages in an isolated, maximized app window."""

import os
import subprocess
import winreg
from pathlib import Path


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
                executable, _ = winreg.QueryValueEx(registered, "")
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
