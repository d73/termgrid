import contextlib
import ctypes
import os
import sys
import unittest
from ctypes import wintypes

sys.path.insert(0, os.getcwd())
agent_root = os.environ.get("TERMGRID_AGENT_TEST_ROOT")
if agent_root:
    sys.path.insert(0, agent_root)
user = ctypes.WinDLL("user32", use_last_error=True)
kernel = ctypes.WinDLL("kernel32", use_last_error=True)
kernel.GetCurrentThreadId.restype = wintypes.DWORD
user.GetThreadDesktop.argtypes = [wintypes.DWORD]
user.GetThreadDesktop.restype = wintypes.HANDLE
user.GetUserObjectInformationW.argtypes = [
    wintypes.HANDLE,
    ctypes.c_int,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
]
desk = user.GetThreadDesktop(kernel.GetCurrentThreadId())
name = ctypes.create_unicode_buffer(256)
needed = wintypes.DWORD()
with open(os.environ["TERMGRID_TEST_REPORT"], "w", encoding="utf-8") as report:
    if (
        not user.GetUserObjectInformationW(desk, 2, name, ctypes.sizeof(name), ctypes.byref(needed))
        or name.value != os.environ["TERMGRID_TEST_DESKTOP"]
    ):
        report.write("Refused to run: test process is not on the isolated desktop.\n")
        sys.exit(2)
    report.write("Verified test process is on the isolated, never-switched desktop.\n")
    report.flush()
    only = os.environ.get("TERMGRID_TEST_ONLY")
    if only:
        sys.path.insert(0, os.path.join(os.getcwd(), "tests"))
    suite = unittest.defaultTestLoader.loadTestsFromName(only) if only else unittest.defaultTestLoader.discover("tests")
    if agent_root:
        suite.addTests(
            unittest.defaultTestLoader.discover(os.path.join(agent_root, "tests"), pattern="test_pty_bridge.py")
        )
    with contextlib.redirect_stdout(report), contextlib.redirect_stderr(report):
        result = unittest.TextTestRunner(stream=report, verbosity=2).run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
