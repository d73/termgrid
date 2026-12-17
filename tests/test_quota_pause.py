"""Quota-pause v1 tests with synthetic events and a local room stub."""

import asyncio
import json
import os
import tempfile
import threading
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock

from backend.panes import Pane
from backend.quota_pause import ClaudeHookEvent, QuotaReporter, interpret_claude_hook

if __package__:
    from ._test_paths import TEMP
else:
    from _test_paths import TEMP


PROVIDER_SESSION = "provider-fixture"
PAUSE = {"state": "quota_paused", "reason": "both", "retry_at": "2026-12-13T12:10:00Z"}
RECOVERY = {"state": "recovered", "reason": None, "retry_at": None}
ACTIVE_HOOK = ClaudeHookEvent(
    "StopFailure", PROVIDER_SESSION, main_session=True, error="rate_limit",
    quota_exhausted=True, spend_limit_exhausted=True,
    retry_at=datetime(2026, 12, 13, 4, 10, tzinfo=timezone(timedelta(hours=-8))),
)
SUCCESS_HOOK = ClaudeHookEvent("Stop", PROVIDER_SESSION, main_session=True, successful=True)
SPEND_HOOK = ClaudeHookEvent(
    "StopFailure", PROVIDER_SESSION, main_session=True, error="billing_error", spend_limit_exhausted=True,
)


class DetectionTests(unittest.TestCase):
    def test_pinned_fixture_detection(self):
        fixture_path = os.environ.get("TERMGRID_QUOTA_FIXTURE")
        if not fixture_path:
            self.skipTest("Set TERMGRID_QUOTA_FIXTURE to the pinned dChatroom fixture")
        fixture = json.loads(Path(fixture_path).read_text(encoding="utf-8"))
        trusted_hooks = {"claude_active": ACTIVE_HOOK, "spend_only": SPEND_HOOK, "successful_turn": SUCCESS_HOOK}
        self.assertEqual(len(fixture["detection"]), 8)
        for case in fixture["detection"]:
            with self.subTest(case=case["id"]):
                event = trusted_hooks.get(case["id"], case["text"])
                expected = case["expected"] if case["expected"]["state"] != "unchanged" else None
                self.assertEqual(interpret_claude_hook(event, PROVIDER_SESSION), expected)

    def test_evidence_requires_explicit_main_session_events(self):
        self.assertEqual(interpret_claude_hook(ACTIVE_HOOK, PROVIDER_SESSION), PAUSE)
        self.assertEqual(interpret_claude_hook(SUCCESS_HOOK, PROVIDER_SESSION), RECOVERY)
        self.assertEqual(interpret_claude_hook(SPEND_HOOK, PROVIDER_SESSION), {
            "state": "quota_paused", "reason": "spend_limit", "retry_at": None,
        })
        for event in (
            "Usage limit reached", {"hook_event_name": "StopFailure"}, replace(ACTIVE_HOOK, main_session=False),
            replace(ACTIVE_HOOK, quota_exhausted=False), replace(ACTIVE_HOOK, provider_session="wrong"),
            replace(SUCCESS_HOOK, interrupted=True), replace(SUCCESS_HOOK, replayed=True),
            replace(SUCCESS_HOOK, continuation=True), replace(SUCCESS_HOOK, successful=False),
        ):
            with self.subTest(event=event):
                self.assertIsNone(interpret_claude_hook(event, PROVIDER_SESSION))
        missing_zone = replace(ACTIVE_HOOK, retry_at=ACTIVE_HOOK.retry_at.replace(tzinfo=None))
        self.assertIsNone(interpret_claude_hook(missing_zone, PROVIDER_SESSION)["retry_at"])


class PaneQuotaTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=TEMP)
        self.addCleanup(self.temp.cleanup)
        self.token = "F" * 43
        self.credential = Path(self.temp.name) / "producer.env"
        self.credential.write_text(f"QUOTA_PRODUCER_TOKEN={self.token}\n", encoding="utf-8")
        self.requests = []
        self.results = []

        def serve(handler):
            request = json.loads(handler.rfile.read(int(handler.headers["Content-Length"])))
            self.requests.append((handler.path, handler.headers["Authorization"], request))
            status, body = self.results.pop(0) if self.results else (200, {"result": "accepted", "seq": request["seq"]})
            handler.send_response(status)
            if status == 302:
                handler.send_header("Location", "/must-not-follow")
            handler.end_headers()
            handler.wfile.write(json.dumps(body).encode())

        class StubRoom(BaseHTTPRequestHandler):
            do_POST = serve

            def log_message(self, _format, *_args):
                pass

        self.room = ThreadingHTTPServer(("127.0.0.1", 0), StubRoom)
        thread = threading.Thread(target=self.room.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()

        def close_room():
            self.room.shutdown()
            self.room.server_close()
            thread.join()
        self.addCleanup(close_room)

    def reporter(self, generation="generation-a"):
        return QuotaReporter(
            f"http://127.0.0.1:{self.room.server_port}", self.credential, agent="fixture-agent", generation=generation,
        )

    @staticmethod
    def active_pane(generation):
        pane = Pane({"id": "fixture", "title": "Fixture", "role": "agent"}, asyncio.get_running_loop())
        pane.lifecycle.running()
        pane.session_generation = generation
        pane.process = Mock(exitstatus=0)
        return pane

    async def requests_until(self, count):
        async with asyncio.timeout(4):
            while len(self.requests) < count:
                await asyncio.sleep(0.01)

    async def test_pause_and_recovery_are_bound_to_current_pane_and_never_write_input(self):
        pane = self.active_pane("generation-a")
        source = object()
        self.assertFalse(pane.observe_quota_hook(source, ACTIVE_HOOK))
        self.assertFalse(pane.bind_quota_source(source, PROVIDER_SESSION, self.reporter("stale")))
        self.assertTrue(pane.bind_quota_source(source, PROVIDER_SESSION, self.reporter()))
        self.assertFalse(pane.bind_quota_source(object(), PROVIDER_SESSION, self.reporter()))
        self.assertFalse(pane.observe_quota_hook(object(), ACTIVE_HOOK))
        self.assertFalse(pane.observe_quota_hook(source, replace(ACTIVE_HOOK, provider_session="other-pane")))
        pane._publish(b"Usage limit reached")
        self.assertIsNone(pane.quota_pause)
        self.assertEqual(self.requests, [])
        queue = asyncio.Queue()
        pane.connections.subscribe(queue)
        self.assertTrue(pane.observe_quota_hook(source, ACTIVE_HOOK))
        self.assertEqual(pane.snapshot()["quotaPause"], PAUSE)
        self.assertEqual(queue.get_nowait(), ("quota_pause", PAUSE))
        await self.requests_until(1)
        self.assertEqual(self.requests[0], (
            "/api/quota-pause/v1/reports", f"Bearer {self.token}",
            {"version": 1, "agent": "fixture-agent", "session": "generation-a", "seq": 1} | PAUSE,
        ))
        self.assertFalse(pane.observe_quota_hook(source, ACTIVE_HOOK))
        self.assertFalse(pane.observe_quota_hook(source, replace(SUCCESS_HOOK, successful=False)))
        self.assertTrue(pane.observe_quota_hook(source, SUCCESS_HOOK))
        self.assertNotIn("quotaPause", pane.snapshot())
        self.assertEqual(queue.get_nowait(), ("quota_pause", RECOVERY))
        await self.requests_until(2)
        self.assertEqual(self.requests[1][2], {
            "version": 1, "agent": "fixture-agent", "session": "generation-a", "seq": 2,
        } | RECOVERY)
        pane.process.write.assert_not_called()
        pane._exited(pane.process)
        self.assertFalse(pane.observe_quota_hook(source, ACTIVE_HOOK))
        self.assertEqual(len(self.requests), 2)

    async def test_retries_same_sequence_and_acknowledges_duplicate(self):
        self.results.extend([(503, {}), (200, {"result": "duplicate", "seq": 1})])
        pane = self.active_pane("generation-a")
        source = object()
        self.assertTrue(pane.bind_quota_source(source, PROVIDER_SESSION, self.reporter()))
        self.assertTrue(pane.observe_quota_hook(source, ACTIVE_HOOK))
        delivery = pane._quota_session._delivery
        await delivery
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.requests[0], self.requests[1])
        self.assertEqual(pane.quota_pause, PAUSE)
        pane._exited(pane.process)

    async def test_recovery_between_two_pauses_reaches_the_receiver_with_a_fresh_grace_period(self):
        pane = self.active_pane("generation-a")
        source = object()
        first_send = threading.Event()
        release_first = threading.Event()
        old_deadline, new_deadline = 10, 17
        pause_deadline = None
        received = []

        def receive(seq, state):
            nonlocal pause_deadline
            received.append(seq)
            if len(received) == 1:
                first_send.set()
                if not release_first.wait(3):
                    raise TimeoutError("Fixture did not release first report")
                return "retry"
            if seq == 1 and pause_deadline is None:
                pause_deadline = old_deadline
            elif state["state"] == "recovered":
                pause_deadline = None
            elif seq == 3 and pause_deadline is None:
                pause_deadline = new_deadline
            return "accepted"

        reporter = Mock(generation="generation-a")
        reporter.send.side_effect = receive
        self.assertTrue(pane.bind_quota_source(source, PROVIDER_SESSION, reporter))
        self.assertTrue(pane.observe_quota_hook(source, ACTIVE_HOOK))
        delivery = pane._quota_session._delivery
        try:
            self.assertTrue(await asyncio.to_thread(first_send.wait, 2))
            self.assertTrue(pane.observe_quota_hook(source, SUCCESS_HOOK))
            self.assertTrue(pane.observe_quota_hook(source, ACTIVE_HOOK))
        finally:
            release_first.set()
        await asyncio.wait_for(delivery, 4)
        self.assertEqual(received, [1, 1, 2, 3])
        self.assertEqual(pause_deadline, new_deadline)
        pane._exited(pane.process)

    async def test_exit_and_new_generation_reject_old_source(self):
        pane = self.active_pane("generation-a")
        source = object()
        self.assertTrue(pane.bind_quota_source(source, PROVIDER_SESSION, self.reporter()))
        self.assertTrue(pane.observe_quota_hook(source, ACTIVE_HOOK))
        await self.requests_until(1)
        pane._exited(pane.process)
        self.assertIsNone(pane.quota_pause)
        pane.lifecycle.running()
        pane.session_generation = "generation-b"
        self.assertFalse(pane.bind_quota_source(source, PROVIDER_SESSION, self.reporter()))
        self.assertTrue(pane.bind_quota_source(object(), PROVIDER_SESSION, self.reporter("generation-b")))
        self.assertFalse(pane.observe_quota_hook(source, SUCCESS_HOOK))
        self.assertEqual(len(self.requests), 1)

    async def test_denied_or_stale_binding_blocks_further_delivery(self):
        for status, result in ((403, "denied"), (409, "stale")):
            with self.subTest(result=result):
                self.results.append((status, {"result": result}))
                pane = self.active_pane("generation-a")
                source = object()
                self.assertTrue(pane.bind_quota_source(source, PROVIDER_SESSION, self.reporter()))
                self.assertTrue(pane.observe_quota_hook(source, ACTIVE_HOOK))
                await pane._quota_session._delivery
                self.assertTrue(pane.observe_quota_hook(source, SUCCESS_HOOK))
                self.assertIsNone(pane._quota_session._delivery)
                pane._exited(pane.process)
        self.assertEqual(len(self.requests), 2)

    async def test_rejects_redirect_and_invalid_ack(self):
        reporter = self.reporter()
        self.results.extend([(302, {}), (200, {"result": "accepted", "seq": 99}), (400, {"result": "invalid"})])
        for _ in range(3):
            self.assertEqual(await asyncio.to_thread(reporter.send, 1, PAUSE), "invalid")
        self.assertEqual(len(self.requests), 3)
        self.assertTrue(all(request[0] == "/api/quota-pause/v1/reports" for request in self.requests))
        self.credential.unlink()
        self.assertEqual(reporter.send(1, PAUSE), "denied")
        with self.assertRaises(ValueError):
            QuotaReporter("http://example.com", self.credential, agent="fixture-agent", generation="generation-a")


if __name__ == "__main__":
    unittest.main()
