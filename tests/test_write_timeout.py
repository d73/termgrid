"""Ownership stays locked while a timed-out write thread is unwinding."""

import asyncio
import threading
import unittest
from unittest.mock import AsyncMock, patch

from backend.api import ws_routes
from backend.api.pane_routes import pane_action
from backend.api.ws_routes import terminal_socket
from backend.app_state import AppState
from backend.pane_start import cleanup_completed_start, start_pane
from backend.panes import Pane
from backend.terminal_session import guarded_terminal_write


class WriteTimeoutTests(unittest.IsolatedAsyncioTestCase):
    async def test_output_while_connect_waits_is_replayed_after_owner_frame(self):
        pane = Pane({"id": "x", "title": "X", "role": "cmd"}, asyncio.get_running_loop())
        pane.lifecycle.running()
        state = AppState(panes={"x": pane})
        received = asyncio.Event()
        frames = []

        class Socket:
            async def send_json(self, value):
                frames.append(value)

            async def send_bytes(self, value):
                frames.append(value)
                received.set()

            async def receive(self):
                await received.wait()
                return {"type": "websocket.disconnect"}

        await pane.input_gate.acquire()
        try:
            with patch.object(ws_routes, "authorize_socket", AsyncMock(return_value=True)):
                task = asyncio.create_task(terminal_socket(state, Socket(), "x"))
                await asyncio.sleep(0)
                pane._publish(b"during-connect")
                pane.input_gate.release()
                await asyncio.wait_for(task, 2)
            self.assertEqual(frames, [{"inputOwner": True}, b"during-connect", {"replayEnd": True}])
        finally:
            if pane.input_gate.locked():
                pane.input_gate.release()

    async def test_late_cleanup_does_not_touch_replacement_start(self):
        pane = Pane({"id": "x", "title": "X", "role": "cmd"}, asyncio.get_running_loop())
        old_process, old_bridge = object(), AsyncMock()
        new_process, new_bridge = object(), AsyncMock()
        pane.process, pane.bridge = old_process, old_bridge
        await pane.input_gate.acquire()
        cleanup = asyncio.create_task(cleanup_completed_start(pane, old_process, old_bridge))
        try:
            await asyncio.sleep(0.02)
            self.assertFalse(cleanup.done())
            pane.process, pane.bridge = new_process, new_bridge
            pane.lifecycle.running()
            pane.input_gate.release()
            await cleanup
            self.assertEqual(pane.status, "running")
            self.assertIs(pane.bridge, new_bridge)
            new_bridge.close.assert_not_awaited()
            old_bridge.close.assert_not_awaited()
        finally:
            if pane.input_gate.locked():
                pane.input_gate.release()
            await asyncio.gather(cleanup, return_exceptions=True)

    async def test_cancel_while_waiting_does_not_touch_existing_bridge(self):
        pane = Pane(
            {"id": "x", "title": "X", "role": "cmd", "command": ["test"], "ptyBridge": True}, asyncio.get_running_loop()
        )
        bridge = pane.bridge = AsyncMock()
        pane.bridge_env = {"TOKEN": "existing"}
        await pane.input_gate.acquire()
        task = asyncio.create_task(start_pane(pane))
        await asyncio.sleep(0.02)
        task.cancel()
        pane.input_gate.release()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertIs(pane.bridge, bridge)
        self.assertEqual(pane.bridge_env, {"TOKEN": "existing"})
        bridge.close.assert_not_awaited()
        self.assertFalse(pane.input_gate.locked())

    async def test_cancelled_start_keeps_gate_until_worker_stops_pane(self):
        entered, finish = threading.Event(), threading.Event()
        pane = Pane({"id": "x", "title": "X", "role": "cmd", "command": ["test"]}, asyncio.get_running_loop())

        def start(*, input_gate_held=False):
            self.assertTrue(input_gate_held)
            entered.set()
            finish.wait(3)
            pane.lifecycle.running()

        pane.start = start
        pane.stop = pane.lifecycle.stopped
        task = asyncio.create_task(start_pane(pane))
        try:
            self.assertTrue(await asyncio.to_thread(entered.wait, 1))
            task.cancel()
            await asyncio.sleep(0.02)
            self.assertTrue(pane.input_gate.locked())
            with self.assertRaisesRegex(RuntimeError, "input is still in progress"):
                await start_pane(pane)
            self.assertTrue(pane.input_gate.locked())
            finish.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertEqual(pane.status, "stopped")
            self.assertFalse(pane.input_gate.locked())
        finally:
            finish.set()
            await asyncio.gather(task, return_exceptions=True)

    async def test_start_waits_for_a_short_write(self):
        pane = Pane({"id": "x", "title": "X", "role": "cmd", "command": ["test"]}, asyncio.get_running_loop())
        pane.start = lambda **kwargs: pane.lifecycle.running()
        state = AppState(panes={"x": pane})
        await pane.input_gate.acquire()
        task = asyncio.create_task(pane_action(state, "x", "start"))
        try:
            await asyncio.sleep(0.02)
            self.assertFalse(task.done())
            pane.input_gate.release()
            result = await asyncio.wait_for(task, 1)
            self.assertEqual(result["pane"]["status"], "running")
        finally:
            if pane.input_gate.locked():
                pane.input_gate.release()
            await asyncio.gather(task, return_exceptions=True)

    async def test_timeout_closes_job_and_waits_for_writer(self):
        started, closed, finish = threading.Event(), threading.Event(), threading.Event()

        class Process:
            def write(self, data):
                started.set()
                closed.wait(2)
                finish.wait(2)
                raise OSError("pipe closed")

        class Job:
            def close(self):
                closed.set()

        pane = Pane({"id": "x", "title": "X", "role": "cmd"}, asyncio.get_running_loop())
        pane.lifecycle.running()
        pane.process, pane.job = Process(), Job()
        owner = asyncio.Queue()
        pane.connections.attach(owner)
        task = asyncio.create_task(guarded_terminal_write(pane, owner, "x", timeout=0.05))
        try:
            self.assertTrue(await asyncio.to_thread(started.wait, 1))
            self.assertTrue(await asyncio.to_thread(closed.wait, 1))
            self.assertEqual(pane.status, "stopped")
            self.assertTrue(pane.input_gate.locked())
            with self.assertRaisesRegex(RuntimeError, "input is still in progress"):
                pane.start()
            waiter = asyncio.create_task(pane.input_gate.acquire())
            await asyncio.sleep(0.02)
            self.assertFalse(waiter.done())
            finish.set()
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                await task
            await asyncio.wait_for(waiter, 1)
            pane.input_gate.release()
            with self.assertRaisesRegex(RuntimeError, "not running"):
                pane.write("later")
        finally:
            finish.set()
            await asyncio.gather(task, return_exceptions=True)
