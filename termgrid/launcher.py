"""Windowless entry point for the local server and its dedicated Edge app window."""

import os
import subprocess
import sys
from pathlib import Path

from termgrid.control import start
from termgrid.instance_lock import InstanceLock
from termgrid.paths import data_root
from termgrid.service import PORT


def edge_path():
    candidates = [os.environ.get("TERMGRID_EDGE_PATH", "")]
    for key in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        base = os.environ.get(key)
        if base:
            candidates.append(str(Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"))
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    raise RuntimeError("Microsoft Edge was not found. Set TERMGRID_EDGE_PATH to msedge.exe.")


def edge_arguments(executable, port, profile):
    return [
        executable,
        f"--app=http://127.0.0.1:{port}/",
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-mode",
        "--start-minimized",
    ]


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
        edge = edge_path()
        start(PORT)
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = 7  # SW_SHOWMINNOACTIVE
        process = subprocess.Popen(
            edge_arguments(edge, PORT, data / "edge"),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            startupinfo=startup,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return process.wait()
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"termgrid launch failed: {exc}", file=sys.stderr, flush=True)
        return 1
    finally:
        if lock:
            lock.close()
        stream.close()


if __name__ == "__main__":
    raise SystemExit(main())
