import asyncio
import threading
import time
import unittest
from importlib.util import find_spec
from unittest.mock import Mock, patch
from uuid import uuid4

from backend.api.pane_routes import pane_action
from backend.app_state import AppState
from backend.bridge import PaneBridge, read_frame, write_frame
from backend.panes import Pane


class FakePane:
    def __init__(self):
        self.received = []
        self.screen = self

    def snapshot(self):
        return {"type": "screen", "valid": True, "rows": ["visible"]}

    def inject(self, text):
        self.received.append(text)


class BridgeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.pane = FakePane()
        self.bridge = PaneBridge(self.pane)
        info = await self.bridge.start()
        self.port = int(info["TERMGRID_BRIDGE_PORT"])

    async def asyncTearDown(self):
        await self.bridge.close()

    async def test_shutdown_with_idle_connected_client(self):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        try:
            await write_frame(writer, {"type": "hello", "token": self.bridge.token})
            self.assertEqual(await read_frame(reader), {"type": "ready"})
            await asyncio.wait_for(self.bridge.close(), 2)
            self.assertEqual(await asyncio.wait_for(reader.read(), 2), b"")
        finally:
            writer.close()
            await writer.wait_closed()

    async def test_authenticated_shutdown_notification(self):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        await write_frame(writer, {"type": "hello", "token": self.bridge.token})
        self.assertEqual(await read_frame(reader), {"type": "ready"})
        await write_frame(writer, {"type": "wait_shutdown"})
        self.bridge.request_shutdown()
        self.assertEqual(await asyncio.wait_for(read_frame(reader), 1), {"type": "shutdown"})
        writer.close()
        await writer.wait_closed()

    async def test_authentication_and_deduplicated_retry(self):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        await write_frame(writer, {"type": "hello", "token": "wrong"})
        self.assertEqual(await reader.read(), b"")
        self.assertFalse(self.bridge.startup_finished.is_set())
        writer.close()
        await writer.wait_closed()
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        await write_frame(writer, {"type": "hello", "token": self.bridge.token})
        self.assertEqual(await read_frame(reader), {"type": "ready"})
        self.assertTrue(self.bridge.startup_finished.is_set())
        await write_frame(writer, {"type": "screen"})
        self.assertEqual(await read_frame(reader), {"type": "screen", "valid": True, "rows": ["visible"]})
        message = {"type": "inject", "id": "a" * 32, "text": "test prompt"}
        for _ in range(2):
            await write_frame(writer, message)
            self.assertEqual(await read_frame(reader), {"type": "accepted", "id": "a" * 32})
        self.assertEqual(self.pane.received, ["test prompt"])
        other_reader, other_writer = await asyncio.open_connection("127.0.0.1", self.port)
        await write_frame(other_writer, {"type": "hello", "token": self.bridge.token})
        self.assertEqual(await read_frame(other_reader), {"type": "ready"})
        await write_frame(other_writer, {"type": "screen"})
        self.assertEqual(await read_frame(other_reader), {"type": "screen", "valid": True, "rows": ["visible"]})
        other_writer.close()
        await other_writer.wait_closed()
        writer.close()
        await writer.wait_closed()

    async def test_reconnect_during_both_injection_waits_uses_one_reservation(self):
        await self.check_reconnect(accepted=True)

    async def test_unconfirmed_paste_survives_reconnect_without_acknowledgement(self):
        await self.check_reconnect(accepted=False)

    async def check_reconnect(self, *, accepted):
        waiting_for_composer = threading.Event()
        ready = threading.Event()
        pasted = threading.Event()
        finish = threading.Event()
        writes = []

        def inject(text):
            waiting_for_composer.set()
            if not ready.wait(3):
                raise RuntimeError("composer wait timed out")
            writes.append(text)
            pasted.set()
            if not finish.wait(3) or not accepted:
                raise RuntimeError("paste readiness timed out")
            writes.append("\r")

        self.pane.inject = inject
        request_id = "b" * 32
        writers = []

        async def connect():
            reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
            writers.append(writer)
            await write_frame(writer, {"type": "hello", "token": self.bridge.token})
            self.assertEqual(await read_frame(reader), {"type": "ready"})
            await write_frame(writer, {"type": "inject", "id": request_id, "text": "hello"})
            return reader, writer

        try:
            _, original = await connect()
            self.assertTrue(await asyncio.to_thread(waiting_for_composer.wait, 1))
            self.assertEqual(writes, [])
            original.close()
            _, retry_before_paste = await connect()
            self.assertIn(request_id, self.bridge.requests)
            ready.set()
            self.assertTrue(await asyncio.to_thread(pasted.wait, 1))
            retry_before_paste.close()
            final_reader, _ = await connect()
            self.assertEqual(writes, ["hello"])
            self.assertFalse(final_reader.at_eof())
            finish.set()
            if accepted:
                self.assertEqual(await asyncio.wait_for(read_frame(final_reader), 1),
                                 {"type": "accepted", "id": request_id})
                self.assertEqual(writes, ["hello", "\r"])
            else:
                self.assertEqual(await asyncio.wait_for(final_reader.read(), 1), b"")
                retention = self.bridge.requests[request_id][0] - asyncio.get_running_loop().time()
                self.assertGreaterEqual(retention, 60)
                next_reader, _ = await connect()
                self.assertEqual(await asyncio.wait_for(next_reader.read(), 1), b"")
                self.assertEqual(writes, ["hello"])
        finally:
            ready.set()
            finish.set()
            for writer in writers:
                writer.close()
                await writer.wait_closed()

    async def test_opt_in_failure_details_are_safe_and_replayed_without_another_paste(self):
        prompt = "private fixture prompt"
        cases = (
            (RuntimeError("interactive input cancelled the injection"), "interactive", "interactive_cancel", "RuntimeError"),
            (RuntimeError("pane write was incomplete"), "write", "write_incomplete", "RuntimeError"),
            (RuntimeError("pane stopped during injection"), "session", "session_changed", "RuntimeError"),
            (ValueError(prompt), "injection", "unknown", "ValueError"),
            (type(prompt, (RuntimeError,), {})(prompt), "injection", "unknown", "Exception"),
        )
        for exc, stage, reason, exception_type in cases:
            with self.subTest(reason=reason, exception_type=exception_type):
                self.pane.inject = Mock(side_effect=exc)
                request_id = uuid4().hex
                expected = {
                    "type": "unconfirmed", "id": request_id, "stage": stage,
                    "reason": reason, "exception_type": exception_type,
                }
                with self.assertLogs("backend.bridge", level="WARNING") as records:
                    for details in (True, False, True):
                        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
                        try:
                            await write_frame(writer, {"type": "hello", "token": self.bridge.token})
                            self.assertEqual(await read_frame(reader), {"type": "ready"})
                            message = {"type": "inject", "id": request_id, "text": prompt}
                            if details:
                                message["failure_details"] = True
                            await write_frame(writer, message)
                            if details:
                                self.assertEqual(await asyncio.wait_for(read_frame(reader), 1), expected)
                            self.assertEqual(await asyncio.wait_for(reader.read(), 1), b"")
                        finally:
                            writer.close()
                            await writer.wait_closed()
                self.pane.inject.assert_called_once_with(prompt)
                self.assertEqual(len(records.output), 1)
                self.assertIn(f"stage={stage}, reason={reason}, exception={exception_type}", records.output[0])
                self.assertNotIn(prompt, records.output[0])

    async def test_slow_snapshot_does_not_block_event_loop(self):
        entered, release = threading.Event(), threading.Event()

        def slow_snapshot():
            entered.set()
            release.wait(timeout=3)
            return {"type": "screen", "valid": False, "rows": []}

        self.pane.screen.snapshot = slow_snapshot
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        try:
            await write_frame(writer, {"type": "hello", "token": self.bridge.token})
            self.assertEqual(await read_frame(reader), {"type": "ready"})
            started = time.monotonic()
            await write_frame(writer, {"type": "screen"})
            self.assertTrue(await asyncio.to_thread(entered.wait, 1))
            self.assertLess(time.monotonic() - started, 1)
            await asyncio.wait_for(asyncio.sleep(0.02), timeout=0.5)
            release.set()
            self.assertFalse((await read_frame(reader))["valid"])
        finally:
            release.set()
            writer.close()
            await writer.wait_closed()

    async def test_missing_model_returns_invalid_screen_without_disconnect(self):
        self.pane.screen = None
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        try:
            await write_frame(writer, {"type": "hello", "token": self.bridge.token})
            self.assertEqual(await read_frame(reader), {"type": "ready"})
            await write_frame(writer, {"type": "screen"})
            self.assertEqual(await read_frame(reader), {"type": "screen", "valid": False, "rows": []})
            self.pane.screen = self.pane
            await write_frame(writer, {"type": "screen"})
            self.assertEqual(await read_frame(reader), {"type": "screen", "valid": True, "rows": ["visible"]})
        finally:
            writer.close()
            await writer.wait_closed()


@unittest.skipUnless(find_spec("pyte"), "optional pyte dependency not installed")
class BridgeSessionTests(unittest.IsolatedAsyncioTestCase):
    async def test_bridged_restart_has_a_fresh_screen_and_applies_setting_changes(self):
        pane = Pane({"id": "test", "title": "Test", "role": "shell", "command": ["test"],
                     "cwd": ".", "ptyBridge": True}, asyncio.get_running_loop(), spawn=Mock())

        def spawn_with_output(text):
            process = Mock(exitstatus=0, fileobj=None, _server=None)
            process.read.side_effect = [text, EOFError()]
            process.isalive.return_value = False
            return process, Mock(), Mock()

        state = AppState(panes={"test": pane})
        with patch("backend.winjob.spawn_gated_pty", side_effect=[
            spawn_with_output("first session"), spawn_with_output("second session"),
            spawn_with_output("bridge disabled"),
        ]):
            try:
                await pane_action(state, "test", "start")
                first_model = pane.screen
                await self.assert_screen_contains(pane, "first session")

                await pane_action(state, "test", "restart")
                self.assertIsNot(pane.screen, first_model)
                await self.assert_screen_contains(pane, "second session", absent="first session")

                pane.definition["ptyBridge"] = False
                await self.assert_screen_contains(pane, "second session")
                await pane_action(state, "test", "restart")
                self.assertIsNone(pane.screen)
                self.assertIsNone(pane.bridge)
            finally:
                if pane.bridge:
                    await pane.bridge.close()

    async def assert_screen_contains(self, pane, text, *, absent=None):
        port = int(pane.bridge_env["TERMGRID_BRIDGE_PORT"])
        async with asyncio.timeout(3):
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            try:
                await write_frame(writer, {"type": "hello", "token": pane.bridge.token})
                self.assertEqual(await read_frame(reader), {"type": "ready"})
                while True:
                    await write_frame(writer, {"type": "screen"})
                    snapshot = await read_frame(reader)
                    if snapshot["valid"]:
                        break
                    await asyncio.sleep(0.01)
                rows = "\n".join(snapshot["rows"])
                self.assertIn(text, rows)
                if absent:
                    self.assertNotIn(absent, rows)
            finally:
                writer.close()
                await writer.wait_closed()
