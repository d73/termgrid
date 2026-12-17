import asyncio
import unittest
from types import SimpleNamespace

from backend.pane_connections import PaneConnections
from backend.panes import Pane


class ClientBackpressureTests(unittest.IsolatedAsyncioTestCase):
    async def test_full_focus_notification_disconnects_only_slow_client(self):
        slow, healthy = asyncio.Queue(maxsize=1), asyncio.Queue(maxsize=1)
        clients = PaneConnections()
        clients.attach(slow)
        clients.subscribe(healthy)
        clients.focus(healthy)
        self.assertIs(clients.owner, healthy)
        self.assertNotIn(slow, clients)
        self.assertIn(healthy, clients)
        self.assertEqual(await slow.get(), ("close", None))
        self.assertEqual(await healthy.get(), ("owner", True))

    async def test_overflowed_owner_cannot_reclaim_input_after_disconnect(self):
        clients = PaneConnections()
        slow, next_client = asyncio.Queue(maxsize=1), asyncio.Queue()
        clients.attach(slow)
        clients.broadcast("bytes", b"new")
        self.assertIsNone(clients.owner)
        clients.attach(next_client)
        clients.focus(slow)
        self.assertIs(clients.owner, next_client)
        self.assertEqual(slow.get_nowait(), ("close", None))

    async def test_late_output_cannot_cross_a_restart(self):
        pane = Pane({}, asyncio.get_running_loop())
        client = asyncio.Queue()
        pane.connections.subscribe(client)
        old = pane.process = object()
        pane.loop.call_soon(pane._publish, b"old", old)
        pane.process = object()
        await asyncio.sleep(0)
        self.assertTrue(client.empty())
        self.assertFalse(pane.buffer)

    async def test_exit_closes_full_client_and_notifies_healthy_client(self):
        pane = Pane({"id": "test", "title": "test", "role": "shell"}, asyncio.get_running_loop())
        process = pane.process = SimpleNamespace(exitstatus=7)
        pane.lifecycle.running()
        slow, healthy = asyncio.Queue(maxsize=1), asyncio.Queue(maxsize=1)
        pane.connections.subscribe(slow)
        pane.connections.subscribe(healthy)
        slow.put_nowait(("bytes", b"old"))
        pane._exited(process)
        self.assertEqual(await slow.get(), ("close", None))
        self.assertEqual(await healthy.get(), ("exit", 7))
        self.assertIn(healthy, pane.connections)
        self.assertNotIn(slow, pane.connections)
        self.assertEqual(pane.exit_code, 7)
