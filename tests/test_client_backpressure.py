import asyncio
import unittest
from types import SimpleNamespace

from backend.panes import Pane, enqueue_client


class ClientBackpressureTests(unittest.IsolatedAsyncioTestCase):
    async def test_full_focus_notification_disconnects_only_slow_client(self):
        slow, healthy = asyncio.Queue(maxsize=1), asyncio.Queue(maxsize=1)
        clients = {slow, healthy}
        slow.put_nowait(("bytes", b"old"))
        self.assertFalse(enqueue_client(clients, slow, ("owner", False)))
        self.assertTrue(enqueue_client(clients, healthy, ("owner", True)))
        self.assertEqual(clients, {healthy})
        self.assertEqual(await slow.get(), ("close", None))
        self.assertEqual(await healthy.get(), ("owner", True))

    async def test_late_output_cannot_cross_a_restart(self):
        pane = Pane({}, asyncio.get_running_loop())
        client = asyncio.Queue()
        pane.clients.add(client)
        old = pane.process = object()
        pane.loop.call_soon(pane._publish, b"old", old)
        pane.process = object()
        await asyncio.sleep(0)
        self.assertTrue(client.empty())
        self.assertFalse(pane.buffer)

    async def test_exit_closes_full_client_and_notifies_healthy_client(self):
        pane = Pane({"id": "test", "title": "test", "role": "shell"}, asyncio.get_running_loop())
        process = pane.process = SimpleNamespace(exitstatus=7)
        pane.status = "running"
        slow, healthy = asyncio.Queue(maxsize=1), asyncio.Queue(maxsize=1)
        pane.clients.update((slow, healthy))
        slow.put_nowait(("bytes", b"old"))
        pane._exited(process)
        self.assertEqual(await slow.get(), ("close", None))
        self.assertEqual(await healthy.get(), ("exit", 7))
        self.assertEqual(pane.clients, {healthy})
        self.assertEqual(pane.exit_code, 7)
