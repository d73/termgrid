"""Start the local server and open its interface in the Windows default browser."""

import ctypes
import sys

from termgrid.control import start
from termgrid.instance_lock import InstanceLock
from termgrid.paths import data_root
from termgrid.service import PORT


def open_default_browser(url):
    # Ask Windows to avoid activation; an already-running browser may ignore the show hint.
    result = ctypes.windll.shell32.ShellExecuteW(None, "open", url, None, None, 7)  # SW_SHOWMINNOACTIVE
    if result <= 32:
        raise OSError(f"Windows could not open the default browser (ShellExecute error {result}).")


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
        open_default_browser(f"http://127.0.0.1:{PORT}/")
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
