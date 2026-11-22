"""Report early failures even when the browser window could not be opened."""
import ctypes
import os
import sys


def report(message):
    message = str(message)
    if sys.stderr:
        print(message, file=sys.stderr, flush=True)
    if os.name == "nt" and os.environ.get("TERMGRID_INTERACTIVE") == "1":
        ctypes.windll.user32.MessageBoxW(None, message, "TermGrid error", 0x10)
