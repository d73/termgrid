import asyncio
import unittest
from importlib.util import find_spec
from unittest.mock import Mock, patch

from backend.api.pane_routes import pane_action
from backend.app_state import AppState
from backend.bridge import PaneBridge, read_frame, write_frame
from backend.panes import Pane


class BridgeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.pane = Mock(definition={})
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

    async def test_invalid_token_rejected(self):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        await write_frame(writer, {"type": "hello", "token": "wrong"})
        self.assertEqual(await reader.read(), b"")
        self.assertFalse(self.bridge.startup_finished.is_set())
        writer.close()
        await writer.wait_closed()

    async def test_unmanaged_bridge_rejects_prompt_and_screen_frames(self):
        for kind in ("inject", "screen"):
            reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
            await write_frame(writer, {"type": "hello", "token": self.bridge.token})
            self.assertEqual(await read_frame(reader), {"type": "ready"})
            await write_frame(writer, {"type": kind, "id": "x" * 32, "text": "test"})
            self.assertEqual(await asyncio.wait_for(reader.read(), 1), b"")
            writer.close()
            await writer.wait_closed()
        self.pane.inject.assert_not_called()
        self.pane.screen.snapshot.assert_not_called()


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
        state.lifecycle.started()
        with patch("backend.api.pane_routes.countdown"), patch("backend.winjob.spawn_gated_pty", side_effect=[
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
        async with asyncio.timeout(3):
            while not (snapshot := pane.screen.snapshot())["valid"]:
                await asyncio.sleep(0.01)
            rows = "\n".join(snapshot["rows"])
            self.assertIn(text, rows)
            if absent:
                self.assertNotIn(absent, rows)
