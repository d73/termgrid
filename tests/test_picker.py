import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from backend import picker


class PickerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.layout = SimpleNamespace(path=self.root / "start.jsonc")
        self.defaults = picker.load_defaults_document().object_value()
        self.chat = picker.settings(self.defaults, {})
        self.chat["directory"] = str(self.root)
        self.rules = self.root / "rules.txt"
        self.ready = self.enterContext(patch.object(picker, "ready", return_value=True))
        self.controller = self.enterContext(patch.object(picker, "run_controller"))

    def test_partial_override_preserves_defaults(self):
        chat = picker.settings(self.defaults, {"launcher": {"aiChat": {"openBrowser": True}}})
        self.assertTrue(chat["openBrowser"])
        self.assertEqual(chat["action"], "startIfNeeded")
        self.assertEqual(chat["url"], self.chat["url"])
        self.assertFalse(self.chat["openBrowser"])

    def test_reject_invalid_settings(self):
        for override in ({"url": "https://example.com"}, {"url": "http://localhost:1234/path"},
                         {"enabled": "false"}, {"action": "stop"}, {"openBrower": True}):
            with self.subTest(override=override), self.assertRaises(ValueError):
                picker.settings(self.defaults, {"launcher": {"aiChat": override}})

    def test_disabled_skips_all_chat_operations(self):
        chat = picker.settings(self.defaults, {"launcher": {"aiChat": {"enabled": False, "openBrowser": True}}})
        self.assertEqual(picker.prepare(chat, self.layout, "launch"), (0, ""))
        self.ready.assert_not_called()
        self.controller.assert_not_called()

    def test_reuse_and_optional_browser(self):
        self.assertEqual(picker.prepare(self.chat, self.layout, "launch"), (0, ""))
        self.chat["openBrowser"] = True
        self.assertEqual(picker.prepare(self.chat, self.layout, "launch"), (0, self.chat["url"]))
        self.controller.assert_not_called()

    def test_active_rules_need_decision(self):
        self.rules.write_text("profile rules")
        self.assertEqual(picker.prepare(self.chat, self.layout, "launch")[0], 2)
        self.assertEqual(picker.prepare(self.chat, self.layout, "reuse"), (0, ""))
        self.controller.assert_not_called()
        picker.prepare(self.chat, self.layout, "confirm")
        self.controller.assert_called_once_with(self.root, "restart", self.rules)

    def test_restart_even_without_rules_requires_confirmation(self):
        self.chat["action"] = "restart"
        self.assertEqual(picker.prepare(self.chat, self.layout, "launch")[0], 2)
        self.controller.assert_not_called()

    def test_stopped_room_starts_and_checks_endpoint_again(self):
        self.ready.side_effect = [False, True]
        self.rules.write_text("profile rules")
        picker.prepare(self.chat, self.layout, "launch")
        self.controller.assert_called_once_with(self.root, "start", self.rules)
        self.assertEqual(self.ready.call_count, 2)

    def test_invalid_rules_and_unverified_service_block_launch(self):
        self.rules.mkdir()
        with self.assertRaisesRegex(ValueError, "regular rules file"):
            picker.prepare(self.chat, self.layout, "launch")
        self.ready.side_effect = RuntimeError("wrong service")
        with self.assertRaisesRegex(RuntimeError, "wrong service"):
            picker.prepare(self.chat, self.layout, "launch")
        self.controller.assert_not_called()

    def test_port_mismatch_after_start(self):
        self.ready.return_value = False
        with self.assertRaisesRegex(RuntimeError, "same port"):
            picker.prepare(self.chat, self.layout, "launch")


class ControllerTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows PowerShell controller")
    def test_controller_argv_and_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "test & 100% (room)"
            windows = root / "windows"
            windows.mkdir(parents=True)
            (windows / "server_ctl.ps1").write_text(
                "param($Action, $RulesFile)\n"
                "if ($Action -eq 'restart') { throw 'invalid rules' }\n"
                "[IO.File]::WriteAllText((Join-Path $PSScriptRoot 'args.txt'), \"$Action|$RulesFile\")\n"
            )
            rules = root / "rules.txt"
            picker.run_controller(root, "start", rules)
            self.assertEqual((windows / "args.txt").read_text(), f"start|{rules}")
            with self.assertRaisesRegex(RuntimeError, "invalid rules"):
                picker.run_controller(root, "restart", None)

    def test_probe_rejects_wrong_service_and_redirects(self):
        with patch.object(picker.http.client, "HTTPConnection") as connection:
            response = connection.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"service":"other","ready":true}'
            for status in (200, 302, 503):
                response.status = status
                with self.assertRaisesRegex(RuntimeError, "occupied"):
                    picker.ready("http://localhost:8338")
            response.status = 200
            response.read.return_value = b'{"service":"aichat","ready":false}'
            with self.assertRaisesRegex(RuntimeError, "occupied"):
                picker.ready("http://localhost:8338")
            response.read.return_value = b'{"service":"aichat","ready":true}'
            self.assertTrue(picker.ready("http://localhost:8338"))
            response.read.return_value = b'{"service":"dchatroom","ready":true}'
            self.assertTrue(picker.ready("http://localhost:8338"))
            connection.return_value.request.side_effect = ConnectionRefusedError()
            self.assertFalse(picker.ready("http://localhost:8338"))
