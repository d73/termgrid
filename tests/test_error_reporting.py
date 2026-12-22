import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import launch_entry
from backend import pane_autostart as startup
from backend.pane_autostart import start_automatic
from backend.pane_start import start_pane
from backend.panes import Pane
from tests._test_paths import TEMP


class ErrorReportingTests(unittest.IsolatedAsyncioTestCase):
    async def test_auto_start_failure_exposes_reason_and_working_directory(self):
        pane = Pane({"id": "demo", "title": "Demo", "role": "shell", "cwd": "C:\\missing", "autoStart": True}, asyncio.get_running_loop())
        with patch.object(startup, "start_pane", side_effect=RuntimeError("Executable missing")):
            await start_automatic([pane])
        self.assertEqual(pane.status, "failed")
        self.assertIn("Executable missing", pane.snapshot()["startError"])
        self.assertIn("C:\\missing", pane.snapshot()["startError"])

    async def test_invalid_launch_config_reports_full_path(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            path = Path(directory) / "broken.json"
            path.write_text("{broken", encoding="utf-8")
            with (patch.dict(launch_entry.os.environ, {"TERMGRID_LAUNCH_CONFIG": str(path)}),
                  patch.object(launch_entry, "app_root", return_value=Path(directory)),
                  patch("backend.error_report.report") as report):
                self.assertEqual(launch_entry.main([]), 1)
            message = report.call_args.args[0]
            self.assertIn(f"{path.resolve()}:1:2", message)

    async def test_start_reports_executable_removed_after_preflight(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            missing = Path(directory) / "removed-shell.exe"
            pane = Pane({"id": "test", "title": "Test", "role": "shell", "command": [str(missing)],
                         "cwd": directory}, asyncio.get_running_loop())
            with patch.object(pane, "start") as spawn:
                with self.assertRaisesRegex(RuntimeError, "Executable does not exist"):
                    await start_pane(pane)
            spawn.assert_not_called()
            self.assertIsNone(pane.process)
