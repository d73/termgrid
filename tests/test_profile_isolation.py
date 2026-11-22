import os
import json
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

if __package__:
    from ._test_paths import TEMP
else:
    from _test_paths import TEMP

ROOT = Path(__file__).resolve().parents[1]
OPENER = build_opener(ProxyHandler({}))


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def ready(port):
    try:
        with OPENER.open(f'http://127.0.0.1:{port}/api/health', timeout=.3) as response:
            return response.status == 200
    except OSError:
        return False


@unittest.skipUnless(os.environ.get('TERMGRID_TEST_CONPTY') == '1', 'isolated desktop test only')
class ProfileIsolationTests(unittest.TestCase):
    def test_fresh_generic_server_starts_only_cmd(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            port = free_port()
            env = {**os.environ, 'TERMGRID_PROFILE': 'generic', 'TERMGRID_PORT': str(port), 'TERMGRID_DATA_DIR': tmp}
            process = subprocess.Popen([sys.executable, '-m', 'termgrid.service'], cwd=ROOT, env=env,
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                deadline = time.monotonic() + 20
                while not ready(port) and time.monotonic() < deadline: time.sleep(.1)
                self.assertTrue(ready(port), 'Generic server should start')
                with OPENER.open(f'http://127.0.0.1:{port}/api/bootstrap', timeout=3) as response:
                    boot = json.load(response)
                self.assertEqual(boot['profile'], 'generic')
                self.assertEqual([pane['id'] for pane in boot['panes']], ['launcher'])
                self.assertEqual(boot['panes'][0]['status'], 'running')
                self.assertEqual(boot['panes'][0]['shellType'], 'cmd')
                self.assertTrue(any(shell['id'] == 'cmd' for shell in boot['shells']))
                saved = json.loads((Path(tmp) / 'panes.json').read_text(encoding='utf-8'))
                self.assertFalse(saved[0]['startSupportServices'])
                base = f'http://127.0.0.1:{port}'
                headers = {'Origin': base, 'Content-Type': 'application/json', 'X-Termgrid-Token': boot['sessionToken']}
                payload = {'kind': 'shell', 'name': 'New cmd', 'shell': 'cmd', 'cwd': tmp, 'command': '', 'autoStart': False}
                req = Request(base + '/api/panes', data=json.dumps(payload).encode(), method='POST', headers=headers)
                with OPENER.open(req, timeout=10) as response:
                    created = json.load(response)['pane']
                self.assertNotEqual(created['id'], 'launcher')
                req = Request(base + f"/api/panes/{created['id']}/start", data=b'{}', method='POST', headers=headers)
                with OPENER.open(req, timeout=15) as response:
                    self.assertEqual(json.load(response)['pane']['status'], 'running')
                with OPENER.open(base + '/api/bootstrap', timeout=3) as response:
                    states = {pane['id']: pane['status'] for pane in json.load(response)['panes']}
                self.assertEqual(states['launcher'], 'running')
                self.assertEqual(states[created['id']], 'running')
            finally:
                if process.poll() is None:
                    subprocess.run([sys.executable, '-m', 'termgrid.control', 'stop', '--force'], cwd=ROOT, env=env,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
                try: process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill(); process.wait(timeout=5)

    def test_generic_shell_api_creates_starts_and_edits_without_restart(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            port = free_port()
            Path(tmp, 'panes.json').write_text('[]', encoding='utf-8')
            env = {**os.environ, 'TERMGRID_PROFILE': 'generic', 'TERMGRID_PORT': str(port), 'TERMGRID_DATA_DIR': tmp}
            process = subprocess.Popen([sys.executable, '-m', 'termgrid.service'], cwd=ROOT, env=env,
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       creationflags=subprocess.CREATE_NO_WINDOW)
            base = f'http://127.0.0.1:{port}'
            try:
                deadline = time.monotonic() + 20
                while not ready(port) and time.monotonic() < deadline: time.sleep(.1)
                self.assertTrue(ready(port))
                with OPENER.open(base + '/api/bootstrap') as response: boot = json.load(response)
                self.assertTrue(any(shell['id'] == 'cmd' for shell in boot['shells']))
                headers = {'Origin': base, 'Content-Type': 'application/json', 'X-Termgrid-Token': boot['sessionToken']}
                def request(method, route, value):
                    req = Request(base + route, data=json.dumps(value).encode(), method=method, headers=headers)
                    with OPENER.open(req, timeout=15) as response: return json.load(response)
                options = {'kind': 'shell', 'name': 'Test shell', 'shell': 'cmd', 'cwd': tmp,
                           'command': 'echo TERMGRID_API_PROBE', 'autoStart': True}
                created = request('POST', '/api/panes', options)['pane']
                pane_id = created['id']
                self.assertEqual(created['status'], 'stopped')
                started = request('POST', f'/api/panes/{pane_id}/start', {})['pane']
                self.assertEqual(started['status'], 'running')
                updated = request('PUT', f'/api/panes/{pane_id}', {**options, 'name': 'Updated shell'})['pane']
                self.assertEqual(updated['status'], 'running')
                self.assertEqual(updated['title'], 'Updated shell')
                saved = json.loads(Path(tmp, 'panes.json').read_text(encoding='utf-8'))
                self.assertEqual(saved[0]['title'], 'Updated shell')
                settings = {'version': 1, 'workspaces': [{'id': 'workspace', 'name': 'Test', 'layout': {pane_id: {'x': 0, 'y': 0, 'w': 12, 'h': 12}}}]}
                request('PUT', '/api/settings', {'settings': settings})
                stopped = subprocess.run([sys.executable, '-m', 'termgrid.control', 'stop', '--force'], cwd=ROOT, env=env,
                                         capture_output=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
                self.assertEqual(stopped.returncode, 0, stopped.stderr.decode(errors='replace'))
                process.wait(timeout=10)
                process = subprocess.Popen([sys.executable, '-m', 'termgrid.service'], cwd=ROOT, env=env,
                                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                           creationflags=subprocess.CREATE_NO_WINDOW)
                deadline = time.monotonic() + 20
                while not ready(port) and time.monotonic() < deadline: time.sleep(.1)
                self.assertTrue(ready(port), 'Server should restart')
                with OPENER.open(base + '/api/bootstrap', timeout=3) as response: restored = json.load(response)
                self.assertEqual(restored['panes'][0]['status'], 'running')
                self.assertEqual(restored['panes'][0]['title'], 'Updated shell')
                self.assertIn(pane_id, restored['settings']['workspaces'][0]['layout'])
            finally:
                if process.poll() is None:
                    subprocess.run([sys.executable, '-m', 'termgrid.control', 'stop', '--force'], cwd=ROOT, env=env,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
                try: process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill(); process.wait(timeout=5)

    def test_two_servers_and_control_files_remain_independent(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            processes = []
            try:
                ports = [free_port(), free_port()]
                while ports[1] == ports[0]: ports[1] = free_port()
                environments = []
                for profile, port in zip(('ai', 'generic'), ports):
                    data = Path(tmp) / profile
                    data.mkdir()
                    (data / 'panes.json').write_text('[]', encoding='utf-8')
                    env = {**os.environ, 'TERMGRID_PROFILE': profile, 'TERMGRID_PORT': str(port), 'TERMGRID_DATA_DIR': str(data)}
                    environments.append(env)
                    processes.append(subprocess.Popen([sys.executable, '-m', 'termgrid.service'], cwd=ROOT, env=env,
                                                      stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                                      creationflags=subprocess.CREATE_NO_WINDOW))
                deadline = time.monotonic() + 20
                while not all(ready(port) for port in ports) and time.monotonic() < deadline:
                    time.sleep(.1)
                self.assertTrue(all(ready(port) for port in ports), 'Both isolated servers should start')
                for profile, port in zip(('ai', 'generic'), ports):
                    self.assertTrue((Path(tmp) / profile / f'.termgrid-control-{port}.json').is_file())
                result = subprocess.run([sys.executable, '-m', 'termgrid.control', 'stop'], cwd=ROOT, env=environments[1],
                                        capture_output=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
                self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
                self.assertFalse(ready(ports[1]))
                self.assertTrue(ready(ports[0]), 'Stopping generic must leave the AI instance running')
            finally:
                for process in processes:
                    if process.poll() is None:
                        process.terminate()
                    try: process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill(); process.wait(timeout=5)
