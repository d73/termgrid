"""Launch the real VBS/Edge app only on the verified throwaway desktop."""

import ctypes
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from ctypes import wintypes
from pathlib import Path
from unittest.mock import patch

from termgrid.winjob import Job

ROOT = Path(__file__).resolve().parent.parent
TEMP = ROOT.parent / "Temp"
FRONTEND = Path(os.environ.get("TERMGRID_TEST_FRONTEND", ROOT / "static"))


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


@unittest.skipUnless(os.environ.get("TERMGRID_TEST_UI") == "1", "opt-in isolated-desktop UI test")
class UiLaunchProbe(unittest.TestCase):
    def test_vbs_app_window_and_close_stop(self):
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
        name, needed = ctypes.create_unicode_buffer(256), wintypes.DWORD()
        self.assertTrue(user.GetUserObjectInformationW(desk, 2, name, ctypes.sizeof(name), ctypes.byref(needed)))
        self.assertEqual(name.value, os.environ.get("TERMGRID_TEST_DESKTOP"))
        self.assertTrue(name.value.startswith("termgrid-test-"))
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
        kernel.ResumeThread.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user.EnumDesktopWindows.argtypes = [wintypes.HANDLE, callback_type, wintypes.LPARAM]
        user.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        user.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user.IsWindowVisible.argtypes = [wintypes.HWND]
        user.IsIconic.argtypes = [wintypes.HWND]
        user.IsIconic.restype = wintypes.BOOL
        user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        with tempfile.TemporaryDirectory(prefix="termgrid-ui-test-", dir=TEMP) as tmp:
            # This launch test must never start the user's actual agent sessions.
            (Path(tmp) / "panes.json").write_text("[]", encoding="utf-8")
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            base = f"http://127.0.0.1:{port}"
            env = {
                "TERMGRID_DATA_DIR": tmp,
                "TERMGRID_PORT": str(port),
                "TERMGRID_STATIC_DIR": str(FRONTEND),
                "TERMGRID_PYTHONW": str(Path(sys.executable).with_name("pythonw.exe")),
                "PYTHONPATH": str(ROOT) + os.pathsep + os.environ.get("PYTHONPATH", ""),
            }
            frozen_launcher = os.environ.get("TERMGRID_TEST_FROZEN_LAUNCHER")
            if frozen_launcher:
                env.pop("TERMGRID_STATIC_DIR")
            job, pi = Job(), PROCESS_INFORMATION()
            try:
                with patch.dict(os.environ, env):
                    exe = frozen_launcher or str(Path(os.environ["SYSTEMROOT"]) / "System32" / "wscript.exe")
                    arguments = [exe] if frozen_launcher else [exe, "//B", "//NoLogo", str(ROOT / "start-termgrid.vbs")]
                    command = ctypes.create_unicode_buffer(subprocess.list2cmdline(arguments))
                    startup = STARTUPINFO()
                    startup.cb = ctypes.sizeof(startup)
                    startup.dwFlags, startup.wShowWindow = 1, 0
                    created = kernel.CreateProcessW(
                        exe,
                        command,
                        None,
                        None,
                        False,
                        0x08000004,
                        None,
                        str(ROOT),
                        ctypes.byref(startup),
                        ctypes.byref(pi),
                    )
                    if not created:
                        raise ctypes.WinError(ctypes.get_last_error())
                    job.assign(pi.dwProcessId)
                    kernel.ResumeThread(pi.hThread)

                def windows():
                    found = []

                    @callback_type
                    def collect(hwnd, _):
                        if user.IsWindowVisible(hwnd):
                            text = ctypes.create_unicode_buffer(user.GetWindowTextLengthW(hwnd) + 1)
                            user.GetWindowTextW(hwnd, text, len(text))
                            if "termgrid" in text.value.lower():
                                found.append(hwnd)
                        return True

                    user.EnumDesktopWindows(desk, collect, 0)
                    return found

                deadline = time.monotonic() + 35
                found = []
                while time.monotonic() < deadline:
                    found = windows()
                    if found:
                        try:
                            urllib.request.urlopen(base + "/api/health", timeout=0.5).close()
                            break
                        except OSError:
                            pass
                    time.sleep(0.2)
                self.assertTrue(found, "Edge app window did not appear on the test desktop")
                self.assertTrue(all(user.IsIconic(hwnd) for hwnd in found), "Edge window was not minimized")
                time.sleep(4)
                for hwnd in found:
                    user.PostMessageW(hwnd, 0x10, 0, 0)  # WM_CLOSE, isolated test window only
                deadline = time.monotonic() + 22
                while time.monotonic() < deadline:
                    try:
                        urllib.request.urlopen(base + "/api/health", timeout=0.5).close()
                    except OSError:
                        break
                    time.sleep(0.3)
                else:
                    self.fail("server remained available after the app window closed")
            finally:
                job.close()
                time.sleep(2)  # Let only this test job's descendants release their profile files.
                if pi.hThread:
                    kernel.CloseHandle(pi.hThread)
                if pi.hProcess:
                    kernel.CloseHandle(pi.hProcess)
