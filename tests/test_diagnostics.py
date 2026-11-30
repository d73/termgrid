import json
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException, Request

from backend.diagnostics import LOG_NAME, Diagnostics, append_record, build_version

if __package__:
    from ._test_paths import ROOT, TEMP
else:
    from _test_paths import ROOT, TEMP


class BuildVersionTests(unittest.TestCase):
    def tearDown(self):
        build_version.cache_clear()

    def test_source_diagnostics_read_the_python_manifest(self):
        with (ROOT / "tooling" / "python" / "pyproject.toml").open("rb") as manifest:
            version = tomllib.load(manifest)["project"]["version"]
        with tempfile.TemporaryDirectory(dir=TEMP) as temporary:
            directory = Path(temporary)
            append_record(directory, ROOT, {})
            self.assertEqual(json.loads((directory / LOG_NAME).read_text(encoding="utf-8")), {"build": version})

    def test_frozen_diagnostics_read_the_bundled_version(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as temporary:
            directory = Path(temporary)
            bundle = directory / "_internal"
            bundle.mkdir()
            (bundle / "termgrid-version.txt").write_text("1.2.3\n", encoding="utf-8")
            with patch.object(sys, "_MEIPASS", str(bundle), create=True):
                append_record(directory, directory, {})
            self.assertEqual(json.loads((directory / LOG_NAME).read_text(encoding="utf-8")), {"build": "1.2.3"})


class DiagnosticsTests(unittest.IsolatedAsyncioTestCase):
    async def test_rate_cap_preserves_renderer_events_and_refills(self):
        diagnostics = Diagnostics()
        event = {
            "event": "long_task",
            "timestamp": "2026-11-30T00:14:00.000Z",
            "pageId": "0123456789abcdef",
            "paneCount": 4,
            "durationMs": 75,
        }

        async def report(directory, record):
            async def receive():
                return {"type": "http.request", "body": json.dumps(record).encode(), "more_body": False}

            request = Request({
                "type": "http", "headers": [(b"content-type", b"application/json")],
            }, receive=receive)
            return await diagnostics.report(request, directory, directory)

        with tempfile.TemporaryDirectory(dir=TEMP) as temp, patch("backend.diagnostics.time") as clock:
            directory = Path(temp)
            clock.monotonic.return_value = 100
            for _ in range(4):
                self.assertEqual(await report(directory, event), {"ok": True})
            with self.assertRaises(HTTPException) as limited:
                await report(directory, event)
            self.assertEqual(limited.exception.status_code, 429)
            renderer = {key: value for key, value in event.items() if key != "durationMs"}
            renderer["event"] = "renderer_startup"
            self.assertEqual(await report(directory, renderer), {"ok": True})
            clock.monotonic.return_value += 10
            self.assertEqual(await report(directory, event), {"ok": True})
            saved = [json.loads(line) for line in (directory / LOG_NAME).read_text(encoding="utf-8").splitlines()]
            self.assertEqual(
                [record["event"] for record in saved],
                ["long_task"] * 4 + ["renderer_startup", "long_task"],
            )
            self.assertTrue(all(record["receivedAt"].endswith("Z") for record in saved))
