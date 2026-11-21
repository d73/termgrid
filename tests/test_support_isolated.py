"""Opt-in fake helper process checks on a verified never-switched Windows desktop."""

import ctypes
import json
import os
import subprocess
import sys
import tempfile
import unittest
from ctypes import wintypes
from pathlib import Path
from unittest.mock import patch

from termgrid import support_services

TEMP = Path(r"C:\Users\DL\Documents\Github\Temp")


def desktop_name():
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
    handle = user.GetThreadDesktop(kernel.GetCurrentThreadId())
    name = ctypes.create_unicode_buffer(256)
    size = wintypes.DWORD()
    if not user.GetUserObjectInformationW(handle, 2, name, ctypes.sizeof(name), ctypes.byref(size)):
        raise ctypes.WinError(ctypes.get_last_error())
    return name.value


@unittest.skipUnless(os.environ.get("TERMGRID_TEST_SUPPORT_ISOLATED") == "1", "isolated desktop test is opt-in")
class IsolatedSupportTests(unittest.TestCase):
    def test_fake_helpers_have_no_visible_console_and_inherit_isolated_desktop(self):
        expected = os.environ.get("TERMGRID_TEST_DESKTOP")
        self.assertTrue(expected)
        self.assertEqual(desktop_name(), expected, "refusing to spawn outside the isolated desktop")
        with tempfile.TemporaryDirectory(prefix="termgrid-support-", dir=TEMP) as tmp:
            base = Path(tmp)
            root = base / "termgrid"
            dashboard = base / "localhost-dashboard"
            gateway = base / "ibkr-launcher"
            for path in (root, dashboard, gateway):
                path.mkdir()
            probe = (
                "import ctypes, json, sys\n"
                "from ctypes import wintypes\n"
                "from pathlib import Path\n"
                'u=ctypes.WinDLL("user32",use_last_error=True)\n'
                'k=ctypes.WinDLL("kernel32",use_last_error=True)\n'
                "k.GetCurrentThreadId.restype=wintypes.DWORD\n"
                "k.GetConsoleWindow.restype=wintypes.HWND\n"
                "u.IsWindowVisible.argtypes=[wintypes.HWND]\n"
                "u.GetThreadDesktop.argtypes=[wintypes.DWORD]\n"
                "u.GetThreadDesktop.restype=wintypes.HANDLE\n"
                "u.GetUserObjectInformationW.argtypes=[wintypes.HANDLE,ctypes.c_int,ctypes.c_void_p,"
                "wintypes.DWORD,ctypes.POINTER(wintypes.DWORD)]\n"
                "b=ctypes.create_unicode_buffer(256); n=wintypes.DWORD()\n"
                "ok=u.GetUserObjectInformationW(u.GetThreadDesktop(k.GetCurrentThreadId()),2,b,"
                "ctypes.sizeof(b),ctypes.byref(n))\n"
                'Path(sys.argv[0]+".json").write_text(json.dumps('
                '{"desktop":b.value if ok else "error",'
                '"console_visible":bool(u.IsWindowVisible(k.GetConsoleWindow()))}))\n'
            )
            (dashboard / "launch.js").write_text(probe, encoding="utf-8")
            (gateway / "gateway-tray.ahk").write_text(probe, encoding="utf-8")
            (gateway / "gateway-port-check.ps1").touch()
            executable = getattr(sys, "_base_executable", sys.executable)
            env = {"TERMGRID_NODE_EXE": executable, "TERMGRID_AHK_EXE": executable}
            real_popen = subprocess.Popen
            children = []

            def capture(*args, **kwargs):
                child = real_popen(*args, **kwargs)
                children.append(child)
                return child

            try:
                with (
                    patch.dict(os.environ, env),
                    patch.object(support_services, "app_root", return_value=root),
                    patch.object(support_services, "data_root", return_value=base),
                    patch.object(support_services, "dashboard_ready", return_value=False),
                    patch.object(support_services, "listening", return_value=False),
                    patch.object(support_services.subprocess, "Popen", side_effect=capture),
                ):
                    support_services.start_support_services()
                    self.assertEqual(len(children), 2)
                    for child in children:
                        self.assertEqual(child.wait(timeout=10), 0)
                for file in (dashboard / "launch.js.json", gateway / "gateway-tray.ahk.json"):
                    observed = json.loads(file.read_text(encoding="utf-8"))
                    self.assertEqual(observed, {"desktop": expected, "console_visible": False})
            finally:
                for child in children:
                    if child.poll() is None:
                        child.kill()
                        child.wait(timeout=5)
                support_services._dashboard_child = None
