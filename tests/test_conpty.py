"""Opt-in hidden ConPTY smoke test; never starts an agent."""
import asyncio
import os
import unittest
from termgrid.panes import Pane


@unittest.skipUnless(os.environ.get('TERMGRID_TEST_CONPTY') == '1', 'opt-in Windows ConPTY test')
class ConPTYTest(unittest.IsolatedAsyncioTestCase):
    async def test_cmd_output_and_resize(self):
        pane = Pane({'id': 'test', 'title': 'Test', 'role': 'cmd',
                     'command': [r'C:\Windows\System32\cmd.exe', '/Q', '/K'],
                     'cwd': os.environ['TEMP']}, asyncio.get_running_loop())
        queue = asyncio.Queue(maxsize=512)
        pane.clients.add(queue)
        try:
            pane.start()
            pane.resize(90, 25)
            pane.write('echo TERMGRID_PTY_CHECK\r')
            async def find_marker():
                data = b''
                while b'TERMGRID_PTY_CHECK' not in data:
                    kind, value = await queue.get()
                    if kind == 'bytes':
                        data += value
                return data
            self.assertIn(b'TERMGRID_PTY_CHECK', await asyncio.wait_for(find_marker(), timeout=15))
        finally:
            pane.stop()
            for _ in range(70):
                if not pane.process or not pane.process.isalive():
                    break
                await asyncio.sleep(.1)
            self.assertFalse(pane.process and pane.process.isalive())
