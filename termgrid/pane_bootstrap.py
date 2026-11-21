"""Wait for the parent to place this process in a Job Object before starting a pane."""

import ctypes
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
sys.exit(subprocess.call(sys.argv[2:]))
