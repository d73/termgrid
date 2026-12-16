"""Bridge lifetime during failed and canceled terminal starts."""

import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, patch

from backend.pane_start import start_pane
from backend.panes import Pane


class PaneStartTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.pane = Pane({"id": "x", "command": ["test"], "ptyBridge": True}, asyncio.get_running_loop())
        self.pane.start = Mock()
        self.pane.stop = Mock()
        self.bridge = AsyncMock()
        self.enterContext(patch("backend.pane_start.PaneBridge", return_value=self.bridge))

    def assert_released(self):
        self.bridge.close.assert_awaited_once()
        self.assertIsNone(self.pane.bridge)
        self.assertEqual(self.pane.bridge_env, {})
        self.assertFalse(self.pane.input_gate.locked())

    async def test_failed_bridge_start_closes_partial_bridge(self):
        self.bridge.start.side_effect = OSError("cannot listen")
        with self.assertRaisesRegex(OSError, "cannot listen"):
            await start_pane(self.pane)
        self.pane.start.assert_not_called()
        self.assert_released()

    async def test_process_failure_clears_bridge_credentials(self):
        self.bridge.start.return_value = {"TOKEN": "temporary"}
        self.pane.start.side_effect = OSError("cannot launch")
        with self.assertRaisesRegex(OSError, "cannot launch"):
            await start_pane(self.pane)
        self.assert_released()

    async def test_cancel_during_bridge_start_skips_process(self):
        entered, finish = asyncio.Event(), asyncio.Event()

        async def connect():
            entered.set()
            await finish.wait()
            return {"TOKEN": "temporary"}

        self.bridge.start.side_effect = connect
        task = asyncio.create_task(start_pane(self.pane))
        try:
            await asyncio.wait_for(entered.wait(), 2)
            task.cancel()
            await asyncio.sleep(0)
            self.assertTrue(self.pane.input_gate.locked())
        finally:
            finish.set()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.pane.start.assert_not_called()
        self.pane.stop.assert_called_once()
        self.assert_released()
