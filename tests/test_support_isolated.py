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

from backend import support_services

if __package__:
    from ._test_paths import TEMP
else:
    from _test_paths import TEMP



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
            executable = getattr(sys, "_base_executable", sys.executable)
            env = {"TERMGRID_NODE_EXE": executable, "TERMGRID_AHK_EXE": executable}
            real_popen = subprocess.Popen
            children = []

            def capture(*args, **kwargs):
                command = args[0]
                if command[-1].endswith(".ahk"):
                    # Python stands in for AutoHotkey in the console probe.
                    command = [command[0], command[-1]]
                child = real_popen(command, **kwargs)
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

    def test_real_autohotkey_logs_load_and_runtime_errors_without_stalling(self):
        self.assertEqual(desktop_name(), os.environ["TERMGRID_TEST_DESKTOP"])
        ahk = Path(r"C:\Apps\AutoHotkey\v2\AutoHotkey64.exe")
        if not ahk.is_file():
            self.skipTest("AutoHotkey v2 is not installed at the fallback path")
        root = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory(prefix="termgrid-ahk-", dir=TEMP) as tmp:
            path = Path(tmp)
            helper = path / "broken.ahk"
            log = path / "launcher-support.log"
            env = {"TERMGRID_AHK_EXE": str(ahk), "TERMGRID_GATEWAY_HELPER": str(helper)}
            spawn = subprocess.Popen
            child = None

            def capture(*args, **kwargs):
                nonlocal child
                child = spawn(*args, **kwargs)
                return child

            for source, expected, success in (
                ("if (", 'Missing ")"', False),
                ('SetTimer(() => Integer("invalid"), -10)\nSetTimer(() => ExitApp(), -500)', "Gateway tray error", True),
            ):
                with self.subTest(expected=expected):
                    log.unlink(missing_ok=True)
                    helper.write_text(source, encoding="utf-8")
                    with (
                        patch.object(support_services, "data_root", return_value=path),
                        patch.object(support_services.subprocess, "Popen", side_effect=capture),
                    ):
                        support_services.start_gateway_tray(root, {**os.environ, **env})
                    try:
                        self.assertEqual(child.wait(timeout=5) == 0, success)
                        self.assertIn(expected, log.read_text(encoding="utf-8-sig"))
                    finally:
                        if child.poll() is None:
                            child.kill()
                            child.wait(timeout=5)
