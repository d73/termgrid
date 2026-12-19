import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import picker


class PickerTests(unittest.TestCase):
    def setUp(self):
        self.profile = Path("config/Example/start.jsonc")
        self.messages = []
        self.dashboard = self.enterContext(patch.object(picker, "dashboard_port", return_value=9338))
        self.ready = self.enterContext(patch.object(picker, "ready", return_value=True))
        self.start = self.enterContext(patch.object(picker, "start_chat"))
        self.enterContext(patch.object(picker.time, "sleep"))

    def launch(self):
        picker.prepare(self.profile, self.messages.append)

    def test_ready_room_is_reused(self):
        self.launch()
        self.dashboard.assert_called_once_with()
        self.ready.assert_called_once_with(9338)
        self.start.assert_not_called()
        self.assertEqual(self.messages[-1], "aiChat is ready.")

    def test_offline_starts_once_then_waits(self):
        self.ready.side_effect = [False, False, None, True]
        self.launch()
        self.start.assert_called_once_with(picker.app_root().parent / "aiChat", self.profile.with_name("rules.txt"))
        self.assertEqual(self.ready.call_count, 4)
        self.assertEqual(self.messages[-1], "aiChat is ready.")

    def test_pending_does_not_start_twice(self):
        self.ready.side_effect = [None, None, True]
        self.launch()
        self.start.assert_not_called()

    def test_dashboard_offline_reports_fallback(self):
        self.dashboard.side_effect = ConnectionRefusedError("offline")
        self.launch()
        self.assertIn("offline", self.messages[1])
        self.ready.assert_called_once_with(8338)

    def test_timeout_blocks_launch(self):
        self.ready.return_value = None
        with patch.object(picker.time, "monotonic", side_effect=[0, 61]), self.assertRaisesRegex(RuntimeError, "60"):
            self.launch()
        self.start.assert_not_called()

    def test_controller_failure_blocks_launch(self):
        self.ready.return_value = False
        self.start.side_effect = RuntimeError("startup failed")
        with self.assertRaisesRegex(RuntimeError, "startup failed"):
            self.launch()
        self.assertNotIn("aiChat is ready.", self.messages)


class DashboardTests(unittest.TestCase):
    def test_service_list(self):
        with patch.object(picker.http.client, "HTTPConnection") as connection:
            client = connection.return_value
            response = client.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"services":[{"id":"other","port":1},{"id":"aichat","port":8338}]}'
            self.assertEqual(picker.dashboard_port(), 8338)
            connection.assert_called_once_with("127.0.0.1", 4100, timeout=4)
            client.request.assert_called_once_with("GET", "/api/services")
            response.read.return_value = b'{"services":[]}'
            with self.assertRaises(ValueError):
                picker.dashboard_port()


class ControllerTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows PowerShell controller")
    def test_controller_argv_and_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "test & 100% (room)"
            windows = root / "windows"
            windows.mkdir(parents=True)
            (windows / "server_ctl.ps1").write_text(
                "param($Action, $RulesFile)\n"
                "if (-not $RulesFile) { throw 'invalid rules' }\n"
                "[IO.File]::WriteAllText((Join-Path $PSScriptRoot 'args.txt'), \"$Action|$RulesFile\")\n"
            )
            rules = root / "rules.txt"
            rules.touch()
            picker.start_chat(root, rules)
            self.assertEqual((windows / "args.txt").read_text(), f"start|{rules}")
            with self.assertRaisesRegex(RuntimeError, "invalid rules"):
                picker.start_chat(root, root / "missing.txt")

    def test_probe_rejects_wrong_service_and_redirects(self):
        with patch.object(picker.http.client, "HTTPConnection") as connection:
            response = connection.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"service":"other","ready":true}'
            for status in (200, 302, 503):
                response.status = status
                with self.assertRaisesRegex(RuntimeError, "occupied"):
                    picker.ready(8338)
            response.status = 200
            response.read.return_value = b'{"service":"aichat","ready":false}'
            self.assertIsNone(picker.ready(8338))
            response.status = 503
            self.assertIsNone(picker.ready(8338))
            response.status = 200
            response.read.return_value = b'{"service":"aichat","ready":true}'
            self.assertTrue(picker.ready(8338))
            response.read.return_value = b'{"service":"dchatroom","ready":true}'
            self.assertTrue(picker.ready(8338))
            connection.return_value.request.side_effect = ConnectionRefusedError()
            self.assertFalse(picker.ready(8338))
