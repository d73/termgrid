"""Run termgrid's tests on a new, never-switched Windows desktop."""

import ctypes
import os
import secrets
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path

sys.dont_write_bytecode = True
root = Path(__file__).resolve().parent.parent
if __package__:
    from ._test_paths import TEMP
else:
    from _test_paths import TEMP
temp = TEMP
name = "termgrid-test-" + secrets.token_hex(8)
report = temp / (name + ".txt")
user = ctypes.WinDLL("user32", use_last_error=True)
kernel = ctypes.WinDLL("kernel32", use_last_error=True)


class STARTUPINFO(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR),
        ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD),
        ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD),
        ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD),
        ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD),
        ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.c_void_p),
        ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE),
        ("hStdError", wintypes.HANDLE),
    ]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("hProcess", wintypes.HANDLE),
        ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD),
        ("dwThreadId", wintypes.DWORD),
    ]


user.CreateDesktopW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    ctypes.c_void_p,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.c_void_p,
]
user.CreateDesktopW.restype = wintypes.HANDLE
user.CloseDesktop.argtypes = [wintypes.HANDLE]
kernel.CreateProcessW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.LPWSTR,
    ctypes.c_void_p,
    ctypes.c_void_p,
    wintypes.BOOL,
    wintypes.DWORD,
    ctypes.c_void_p,
    wintypes.LPCWSTR,
    ctypes.POINTER(STARTUPINFO),
    ctypes.POINTER(PROCESS_INFORMATION),
]
kernel.CreateProcessW.restype = wintypes.BOOL
kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
kernel.CloseHandle.argtypes = [wintypes.HANDLE]

desktop = user.CreateDesktopW(name, None, None, 0, 0x01FF, None)
if not desktop:
    raise ctypes.WinError(ctypes.get_last_error())
pi = PROCESS_INFORMATION()
try:
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    os.environ["TERMGRID_TEST_DESKTOP"] = name
    os.environ["TERMGRID_TEST_REPORT"] = str(report)
    os.environ["TERMGRID_TEST_CONPTY"] = "1"
    os.environ["TERMGRID_TEST_PYTHONW"] = "1"
    executable = str(Path(sys.executable).with_name("python.exe"))
    args = [executable, str(root / "tests" / "isolated_child.py")]
    command = ctypes.create_unicode_buffer(subprocess.list2cmdline(args))
    startup = STARTUPINFO()
    startup.cb = ctypes.sizeof(startup)
    startup.lpDesktop = "WinSta0\\" + name
    startup.dwFlags = 1  # STARTF_USESHOWWINDOW
    startup.wShowWindow = 0
    if not kernel.CreateProcessW(
        executable, command, None, None, False, 0x08000000, None, str(root), ctypes.byref(startup), ctypes.byref(pi)
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    outcome = kernel.WaitForSingleObject(pi.hProcess, 120000)
    if outcome != 0:
        kernel.TerminateProcess(pi.hProcess, 1)
        kernel.WaitForSingleObject(pi.hProcess, 5000)
        raise RuntimeError("isolated desktop test timed out")
    code = wintypes.DWORD()
    kernel.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
    print("test_exit:", code.value)
    print(report.read_text(encoding="utf-8") if report.exists() else "No test report")
    if code.value:
        raise SystemExit(code.value)
finally:
    if pi.hThread:
        kernel.CloseHandle(pi.hThread)
    if pi.hProcess:
        kernel.CloseHandle(pi.hProcess)
    user.CloseDesktop(desktop)
