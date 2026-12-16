"""Wait for the parent to place this process in a Job Object before starting a command."""

import ctypes
import os
import signal
import subprocess
import sys
from ctypes import wintypes

k = ctypes.WinDLL("kernel32", use_last_error=True)
k.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
k.OpenEventW.restype = wintypes.HANDLE
k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
k.WaitForSingleObject.restype = wintypes.DWORD
k.CloseHandle.argtypes = [wintypes.HANDLE]

event = k.OpenEventW(0x00100000, False, sys.argv[1])  # SYNCHRONIZE
if not event:
    sys.exit(1)
try:
    if k.WaitForSingleObject(event, 10000) != 0:  # Parent died or never assigned the job.
        sys.exit(1)
finally:
    k.CloseHandle(event)
if sys.argv[2] == "--hidden":
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    sys.exit(subprocess.call(sys.argv[3:], startupinfo=startup, creationflags=subprocess.CREATE_NO_WINDOW,
                             stdin=sys.stdin, stdout=sys.stdout, stderr=sys.stderr))
# Console Ctrl+C reaches the child directly. Keep waiting for its actual
# status instead of letting subprocess.call kill it on KeyboardInterrupt.
# SIG_IGN would also disable interrupts in newly launched console children.
signal.signal(signal.SIGINT, lambda *_: None)
raw_cmd = os.environ.pop("TERMGRID_CMD_RAW", None)
if raw_cmd is not None:
    # cmd /s removes the outer pair; its own parser handles the raw inner syntax.
    command_line = subprocess.list2cmdline(sys.argv[2:]) + ' "' + raw_cmd + '"'
    code = subprocess.call(command_line, executable=sys.argv[2])
else:
    code = subprocess.call(sys.argv[2:])
# Python's sys.exit takes a signed integer on Windows.
sys.exit(130 if code == 0xC000013A else code)
