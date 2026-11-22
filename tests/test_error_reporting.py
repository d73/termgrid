import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import launch_entry, service
from backend.panes import Pane


class ErrorReportingTests(unittest.IsolatedAsyncioTestCase):
    async def test_auto_start_failure_exposes_reason_and_working_directory(self):
        pane = Pane({"id": "demo", "title": "Demo", "role": "shell", "cwd": "C:\\missing", "autoStart": True}, asyncio.get_running_loop())
        with patch.object(service, "start_pane", side_effect=RuntimeError("Executable missing")):
            await service.start_automatic([pane])
        self.assertEqual(pane.status, "failed")
        self.assertIn("Executable missing", pane.snapshot()["startError"])
        self.assertIn("C:\\missing", pane.snapshot()["startError"])

    async def test_invalid_launch_config_reports_full_path(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "broken.json"
            path.write_text("{broken", encoding="utf-8")
            with patch.dict(launch_entry.os.environ, {"TERMGRID_LAUNCH_CONFIG": str(path)}), \
                 patch("backend.error_report.report") as report:
                self.assertEqual(launch_entry.main(), 1)
            message = report.call_args.args[0]
            self.assertIn(str(path.resolve()), message)
            self.assertIn("line 1", message)
