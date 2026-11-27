"""Tests for hidden, opt-out Launcher support services. No real processes are started."""

import asyncio
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from backend import service, support_services
from backend.panes import Pane

if __package__:
    from ._test_paths import TEMP
else:
    from _test_paths import TEMP



class SupportServiceTests(unittest.TestCase):
    def setUp(self):
        support_services._dashboard_child = None
        self.addCleanup(setattr, support_services, "_dashboard_child", None)

    def test_existing_dashboard_is_never_restarted(self):
        with (
            patch.object(support_services, "dashboard_ready", return_value=True),
            patch.object(support_services.subprocess, "Popen") as spawn,
        ):
            support_services.start_dashboard(Path("C:/termgrid"), {})
            spawn.assert_not_called()

    def test_dashboard_identity_requires_local_flag_and_services_list(self):
        with patch.object(support_services.OPENER, "open", return_value=io.BytesIO(b'{"local":true,"services":[]}')):
            self.assertTrue(support_services.dashboard_ready(4100))
        with patch.object(support_services.OPENER, "open", return_value=io.BytesIO(b'{"local":false,"services":[]}')):
            self.assertFalse(support_services.dashboard_ready(4100))

    def test_unrecognized_listener_is_never_restarted(self):
        with (
            patch.object(support_services, "dashboard_ready", return_value=False),
            patch.object(support_services, "listening", return_value=True),
            patch.object(support_services.subprocess, "Popen") as spawn,
        ):
            support_services.start_dashboard(Path("C:/termgrid"), {})
            spawn.assert_not_called()

    def test_dashboard_launch_is_hidden_and_deduplicated_while_starting(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            root = Path(tmp) / "termgrid"
            root.mkdir()
            dashboard = Path(tmp) / "localhost-dashboard"
            dashboard.mkdir()
            (dashboard / "launch.js").touch()
            node = Path(tmp) / "node.exe"
            node.touch()
            child = Mock()
            child.poll.return_value = None
            with (
                patch.object(support_services, "dashboard_ready", return_value=False),
                patch.object(support_services, "listening", return_value=False),
                patch.object(support_services, "data_root", return_value=Path(tmp)),
                patch.object(support_services.subprocess, "Popen", return_value=child) as spawn,
            ):
                env = {"TERMGRID_NODE_EXE": str(node)}
                support_services.start_dashboard(root, env)
                # launch.js may exit just before the detached dashboard binds.
                child.poll.return_value = 0
                support_services.start_dashboard(root, env)
                spawn.assert_called_once()
                args, kwargs = spawn.call_args
                self.assertEqual(args[0], [str(node), str(dashboard / "launch.js"), "--no-open"])
                self.assertTrue(kwargs["creationflags"] & support_services.subprocess.CREATE_NO_WINDOW)
                self.assertTrue(kwargs["creationflags"] & support_services.subprocess.DETACHED_PROCESS)
                self.assertNotIn("shell", kwargs)

    def test_gateway_helper_is_hidden_and_never_launches_gateway(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            root = Path(tmp) / "termgrid"
            root.mkdir()
            gateway = Path(tmp) / "ibkr-launcher"
            gateway.mkdir()
            helper = gateway / "gateway-tray.ahk"
            helper.touch()
            ahk = Path(tmp) / "AutoHotkey64.exe"
            ahk.touch()
            with (
                patch.object(support_services, "data_root", return_value=Path(tmp)),
                patch.object(support_services.subprocess, "Popen") as spawn,
            ):
                support_services.start_gateway_tray(root, {"TERMGRID_AHK_EXE": str(ahk)})
                args, kwargs = spawn.call_args
                handler = root / "scripts" / "launch" / "background-ahk-errors.ahk"
                self.assertEqual(args[0], [str(ahk), "/ErrorStdOut=UTF-8", "/include", str(handler), str(helper)])
                self.assertEqual(Path(kwargs["stderr"].name), Path(tmp) / "launcher-support.log")
                self.assertTrue(kwargs["creationflags"] & support_services.subprocess.CREATE_NO_WINDOW)
                self.assertTrue(kwargs["creationflags"] & support_services.subprocess.DETACHED_PROCESS)
                self.assertNotIn("shell", kwargs)

    def test_gateway_helper_finds_autohotkey_on_supplied_path(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            root = Path(tmp) / "termgrid"
            root.mkdir()
            helper = Path(tmp) / "gateway-tray.ahk"
            helper.touch()
            ahk = Path(tmp) / "AutoHotkey64.exe"
            ahk.touch()
            with (
                patch.object(support_services.shutil, "which", return_value=str(ahk)) as which,
                patch.object(support_services, "data_root", return_value=Path(tmp)),
                patch.object(support_services.subprocess, "Popen") as spawn,
            ):
                support_services.start_gateway_tray(root, {"PATH": str(tmp), "TERMGRID_GATEWAY_HELPER": str(helper)})
                which.assert_called_once_with("AutoHotkey64.exe", path=str(tmp))
                self.assertEqual(spawn.call_args.args[0][0], str(ahk))
                self.assertEqual(spawn.call_args.args[0][-1], str(helper))

    def test_failure_of_one_helper_does_not_prevent_the_other(self):
        with (
            patch.object(support_services, "start_gateway_tray", side_effect=OSError("not available")),
            patch.object(support_services, "start_dashboard") as dashboard,
        ):
            support_services.start_support_services()
            dashboard.assert_called_once()

    def test_fresh_setup_missing_paths_prevent_both_launches(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            base = Path(tmp)
            env = {
                "TERMGRID_DASHBOARD_DIR": str(base / "missing-dashboard"),
                "TERMGRID_GATEWAY_HELPER": str(base / "missing-gateway" / "gateway-tray.ahk"),
                "TERMGRID_AHK_EXE": str(base / "missing-autohotkey.exe"),
            }
            with (
                patch.dict("os.environ", env),
                patch.object(support_services, "app_root", return_value=base / "termgrid"),
                patch.object(support_services, "dashboard_ready", return_value=False),
                patch.object(support_services, "listening", return_value=False),
                patch.object(support_services.subprocess, "Popen") as spawn,
            ):
                support_services.start_support_services()
                spawn.assert_not_called()

    def test_bridge_credentials_are_not_passed_to_helpers(self):
        with (
            patch.dict("os.environ", {"TERMGRID_BRIDGE_TOKEN": "secret", "TERMGRID_BRIDGE_PORT": "1234"}),
            patch.object(support_services, "start_gateway_tray") as gateway,
            patch.object(support_services, "start_dashboard") as dashboard,
        ):
            support_services.start_support_services()
            for call in (gateway.call_args, dashboard.call_args):
                self.assertNotIn("TERMGRID_BRIDGE_TOKEN", call.args[1])
                self.assertNotIn("TERMGRID_BRIDGE_PORT", call.args[1])


class StartSchedulingTests(unittest.IsolatedAsyncioTestCase):
    async def test_launcher_schedules_helpers_and_opt_out_does_not(self):
        with patch.object(service, "start_support_services") as start:
            pane = Pane({"id": "cmd", "role": "shell", "command": ["test"], "startSupportServices": True}, asyncio.get_running_loop())
            pane.start = lambda **kwargs: setattr(pane, "status", "running")
            await service.start_pane(pane)
            await asyncio.gather(*tuple(service.SUPPORT_TASKS))
            start.assert_called_once()
            start.reset_mock()
            pane.definition["startSupportServices"] = False
            await service.start_pane(pane)
            self.assertFalse(service.SUPPORT_TASKS)
            start.assert_not_called()
