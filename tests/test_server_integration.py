"""Opt-in hidden server/real ConPTY test on an isolated data directory and port."""
import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMP = Path(r'C:\Users\DL\Documents\Github\Temp')


@unittest.skipUnless(os.environ.get('TERMGRID_TEST_CONPTY') == '1', 'opt-in Windows ConPTY test')
class ServerIntegrationTest(unittest.TestCase):
    def test_pty_websocket_and_owned_stop(self):
        import websockets
        with tempfile.TemporaryDirectory(prefix='termgrid-server-test-', dir=TEMP) as tmp:
            with socket.socket() as listener:
                listener.bind(('127.0.0.1', 0))
                port = listener.getsockname()[1]
            data = Path(tmp)
            (data / 'panes.json').write_text(json.dumps([{'id': 'test', 'title': 'Test', 'role': 'cmd',
                'command': [r'C:\Windows\System32\cmd.exe', '/Q', '/K'], 'cwd': tmp}]), encoding='utf-8')
            env = os.environ | {'TERMGRID_DATA_DIR': tmp, 'TERMGRID_PORT': str(port)}
            process = subprocess.Popen([sys.executable, '-m', 'termgrid.service'], cwd=ROOT, env=env,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                creationflags=subprocess.CREATE_NO_WINDOW)
            self.addCleanup(lambda: process.poll() is None and process.kill())
            base = f'http://127.0.0.1:{port}'
            origin = {'Origin': base}
            def request(path, payload=None, headers=None, method=None):
                body = None if payload is None else json.dumps(payload).encode()
                req = urllib.request.Request(base + path, data=body, method=method,
                    headers={'Content-Type': 'application/json'} | (headers or {}))
                return json.load(urllib.request.urlopen(req, timeout=2))
            try:
                deadline = time.monotonic() + 15
                while True:
                    try:
                        bootstrap = request('/api/bootstrap')
                        break
                    except OSError:
                        if time.monotonic() > deadline:
                            self.fail('server did not start')
                        time.sleep(.1)
                auth = origin | {'X-Termgrid-Token': bootstrap['sessionToken']}
                request('/api/panes/test/start', {}, auth)
                ticket = request('/api/ws-ticket', {'paneId': 'test'}, auth)['ticket']
                async def exchange():
                    async with websockets.connect(f'ws://127.0.0.1:{port}/ws/term/test?ticket={ticket}', origin=base) as ws:
                        await ws.send(json.dumps({'focus': True}))
                        while True:
                            message = await asyncio.wait_for(ws.recv(), 10)
                            if isinstance(message, str) and json.loads(message).get('inputOwner') is True:
                                break
                        await ws.send(json.dumps({'resize': [90, 25]}))
                        await ws.send(b'echo TERMGRID_SERVER_CHECK\r')
                        output = b''
                        while b'TERMGRID_SERVER_CHECK' not in output:
                            message = await asyncio.wait_for(ws.recv(), 10)
                            if isinstance(message, bytes):
                                output += message
                asyncio.run(exchange())
                token = json.loads((data / f'.termgrid-control-{port}.json').read_text())['token']
                with self.assertRaises(urllib.error.HTTPError) as refused:
                    request('/api/control/stop', {}, {'X-Control-Token': token})
                self.assertEqual(refused.exception.code, 409)
                result = request('/api/control/stop?force=true', {}, {'X-Control-Token': token})
                self.assertTrue(result['ok'])
                self.assertEqual(process.wait(timeout=15), 0)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)
                process.stderr.close()
