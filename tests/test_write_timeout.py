"""Ownership stays locked while a timed-out write thread is unwinding."""
import asyncio
import threading
import unittest

from termgrid.panes import Pane
from termgrid import service
from termgrid.service import guarded_terminal_write


class WriteTimeoutTests(unittest.IsolatedAsyncioTestCase):
    async def test_start_waits_for_a_short_write(self):
        pane = Pane({'id': 'x', 'title': 'X', 'role': 'cmd', 'command': ['test']}, asyncio.get_running_loop())
        pane.start = lambda **kwargs: setattr(pane, 'status', 'running')
        service.PANES['x'] = pane
        await pane.input_gate.acquire()
        task = asyncio.create_task(service.pane_action('x', 'start'))
        try:
            await asyncio.sleep(.02)
            self.assertFalse(task.done())
            pane.input_gate.release()
            result = await asyncio.wait_for(task, 1)
            self.assertEqual(result['pane']['status'], 'running')
        finally:
            if pane.input_gate.locked():
                pane.input_gate.release()
            await asyncio.gather(task, return_exceptions=True)
            service.PANES.pop('x', None)

    async def test_timeout_closes_job_and_waits_for_writer(self):
        started, closed, finish = threading.Event(), threading.Event(), threading.Event()

        class Process:
            def write(self, data):
                started.set()
                closed.wait(2)
                finish.wait(2)
                raise OSError('pipe closed')

        class Job:
            def close(self):
                closed.set()

        pane = Pane({'id': 'x', 'title': 'X', 'role': 'cmd'}, asyncio.get_running_loop())
        pane.status, pane.process, pane.job = 'running', Process(), Job()
        owner = pane.owner = object()
        task = asyncio.create_task(guarded_terminal_write(pane, owner, 'x', timeout=.05))
        try:
            self.assertTrue(await asyncio.to_thread(started.wait, 1))
            self.assertTrue(await asyncio.to_thread(closed.wait, 1))
            self.assertEqual(pane.status, 'stopped')
            self.assertTrue(pane.input_gate.locked())
            with self.assertRaisesRegex(RuntimeError, 'input is still in progress'):
                pane.start()
            waiter = asyncio.create_task(pane.input_gate.acquire())
            await asyncio.sleep(.02)
            self.assertFalse(waiter.done())
            finish.set()
            with self.assertRaisesRegex(RuntimeError, 'timed out'):
                await task
            await asyncio.wait_for(waiter, 1)
            pane.input_gate.release()
            with self.assertRaisesRegex(RuntimeError, 'not running'):
                pane.write('later')
        finally:
            finish.set()
            await asyncio.gather(task, return_exceptions=True)
