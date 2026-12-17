import asyncio
import json
import sys
import tempfile
import threading
import tomllib
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi import HTTPException, Request

from backend.diagnostics import (
    BODY_LIMIT,
    LOG_LIMIT,
    LOG_NAME,
    MAX_PARSER_SESSIONS,
    PARSER_LOG_NAME,
    SERVER_EVENT_FIELDS,
    Diagnostics,
    ParserDiagnostics,
    ParserSession,
    append_record,
    build_version,
    decode_event,
)
from backend.panes import Pane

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


class ParserDiagnosticsTests(unittest.IsolatedAsyncioTestCase):
    def test_feed_times_bytes_and_interval(self):
        screen = Mock()
        with patch("backend.diagnostics.time") as clock:
            clock.monotonic_ns.side_effect = [1000, 1500, 1750]
            clock.thread_time_ns.side_effect = [110, 120, 200, 225]
            clock.perf_counter_ns.side_effect = [1110, 1140, 1200, 1260]
            session = ParserSession("pane", "generation")
            session.feed(screen, b"abc")
            session.feed(screen, b"12345")
            record = session.summary(final=False)
            final = session.summary(final=True)

        self.assertEqual(
            record,
            {
                "event": "screen_parser", "paneId": "pane", "sessionGeneration": "generation",
                "calls": 2, "bytes": 8, "cpuNs": 35, "wallNs": 90, "intervalNs": 500, "final": False,
            },
        )
        self.assertEqual(set(record) - {"event"}, SERVER_EVENT_FIELDS["screen_parser"])
        self.assertEqual((final["calls"], final["bytes"], final["intervalNs"], final["final"]), (0, 0, 250, True))
        with self.assertRaises(ValueError):
            decode_event(json.dumps(record).encode())
        self.assertEqual([call.args for call in screen.feed.call_args_list], [(b"abc",), (b"12345",)])

    async def test_restart_and_shutdown_flush_off_reader_thread(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as temporary:
            directory = Path(temporary)
            diagnostics = ParserDiagnostics(directory, ROOT, asyncio.get_running_loop())
            screen = Mock()
            reader_thread = threading.get_ident()
            writer_threads = []

            def write(*args, **kwargs):
                writer_threads.append(threading.get_ident())
                append_record(*args, **kwargs)

            with patch("backend.diagnostics.append_record", side_effect=write):
                worker = asyncio.create_task(diagnostics.run())
                old = diagnostics.start_session("pane", "old")
                new = diagnostics.start_session("pane", "new")
                old.feed(screen, b"one")
                new.feed(screen, b"two-more")
                await asyncio.to_thread(diagnostics.finish_session, old)
                diagnostics.close()
                await worker
            records = [
                json.loads(line) for line in (directory / PARSER_LOG_NAME).read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual([(r["sessionGeneration"], r["bytes"], r["final"]) for r in records],
                             [("old", 3, True), ("new", 8, True)])
            self.assertEqual(len(writer_threads), 2)
            self.assertNotIn(reader_thread, writer_threads)
            self.assertIsNone(diagnostics.start_session("pane", "after-close"))

    async def test_periodic_flush_and_log_failure_recovery(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as temporary:
            directory = Path(temporary)
            diagnostics = ParserDiagnostics(directory, ROOT, asyncio.get_running_loop())
            first_write = asyncio.Event()
            loop = asyncio.get_running_loop()

            def write(*args, **kwargs):
                if not first_write.is_set():
                    loop.call_soon_threadsafe(first_write.set)
                    raise PermissionError("storage unavailable")
                append_record(*args, **kwargs)

            with patch("backend.diagnostics.PARSER_INTERVAL", 0.01), patch(
                "backend.diagnostics.append_record", side_effect=write,
            ):
                worker = asyncio.create_task(diagnostics.run())
                session = diagnostics.start_session("pane", "generation")
                screen = Mock()
                pane = Pane({"id": "pane"}, loop, parser_diagnostics=diagnostics)
                process = Mock(fileobj=None, _server=None, exitstatus=0)
                pane.process = process
                resume = threading.Event()

                def chunks():
                    yield "first"
                    if resume.wait(2):
                        yield "after-error"
                    raise EOFError

                chunk = chunks()
                process.read.side_effect = lambda _: next(chunk)
                pane.session.job, pane.session.gate, pane.session.screen = Mock(), Mock(), screen
                reader = asyncio.create_task(asyncio.to_thread(
                    pane.session.read, loop, pane._publish, pane._exited, diagnostics, session,
                ))
                try:
                    await asyncio.wait_for(first_write.wait(), 2)
                finally:
                    resume.set()
                    await reader
                    diagnostics.close()
                    await worker
            records = [
                json.loads(line) for line in (directory / PARSER_LOG_NAME).read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual(sum(r["bytes"] for r in records), len(b"after-error"))
            self.assertTrue(records[-1]["final"])
            self.assertEqual(screen.feed.call_count, 2)
            self.assertEqual(list(pane.buffer), [b"first", b"after-error"])

    async def test_session_and_pending_summary_limits(self):
        diagnostics = ParserDiagnostics(TEMP, ROOT, asyncio.get_running_loop())
        sessions = [diagnostics.start_session("pane", str(i)) for i in range(MAX_PARSER_SESSIONS)]
        self.assertIsNone(diagnostics.start_session("pane", "overflow"))
        for session in sessions:
            diagnostics.finish_session(session)
        latest = diagnostics.start_session("pane", "latest")
        diagnostics.finish_session(latest)
        records, closed = diagnostics._drain(periodic=False)
        self.assertFalse(closed)
        self.assertEqual(len(records), MAX_PARSER_SESSIONS)
        self.assertEqual(records[0]["sessionGeneration"], "1")
        self.assertEqual(records[-1]["sessionGeneration"], "latest")

    def test_parser_record_size_and_rotation(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as temporary:
            directory = Path(temporary)
            current, previous = (directory / name for name in (PARSER_LOG_NAME, PARSER_LOG_NAME + ".1"))
            current.write_bytes(b"x" * LOG_LIMIT)
            previous.write_bytes(b"old")
            record = ParserSession("pane", "generation").summary(final=False)
            append_record(directory, ROOT, record, name=PARSER_LOG_NAME)
            self.assertEqual(previous.stat().st_size, LOG_LIMIT)
            self.assertLessEqual(current.stat().st_size, BODY_LIMIT)
            first_line = current.read_bytes()
            append_record(directory, ROOT, {"oversized": "x" * BODY_LIMIT}, name=PARSER_LOG_NAME)
            self.assertEqual(current.read_bytes(), first_line)
            self.assertFalse((directory / LOG_NAME).exists())

class SupportTests(unittest.TestCase):
    def test_only_known_event_counts_leave_the_log(self):
        from backend.support import summary

        with tempfile.TemporaryDirectory(dir=TEMP) as scratch:
            root = Path(scratch).resolve()
            log = root / "data/logs/private-team" / LOG_NAME
            log.parent.mkdir(parents=True)
            log.write_bytes(b'{"event":"renderer_selected","secret":"sentinel"}\n'
                            b'{"event":"sentinel"}\ninvalid sentinel')
            result = summary(root)
            self.assertEqual(result["events"], {"renderer_selected": 1})
            self.assertNotIn("sentinel", json.dumps(result))
            self.assertNotIn("private-team", json.dumps(result))
