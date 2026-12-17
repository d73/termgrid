import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

from backend.layout_config import load_layout
from tests.layout_fixture import isolated_app, write_layout, write_pane_layout
from tests.test_shell_panes import shell_recipes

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
    def test_fresh_generic_server_starts_empty(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            app = isolated_app(Path(tmp))
            port = free_port()
            layout = write_layout(Path(tmp), [{'workspace': 'Workspace', 'id': 'workspace', 'panes': []}],
                                  recipes=shell_recipes(), port=port)
            original = (layout.read_bytes(), layout.stat().st_mtime_ns)
            env = os.environ | {'TERMGRID_INSTANCE_CONFIG': str(layout)}
            process = subprocess.Popen([sys.executable, '-m', 'backend.service'], cwd=app, env=env,
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                deadline = time.monotonic() + 20
                while not ready(port) and time.monotonic() < deadline: time.sleep(.1)
                self.assertTrue(ready(port), 'Generic server should start')
                with OPENER.open(f'http://127.0.0.1:{port}/api/bootstrap', timeout=3) as response:
                    boot = json.load(response)
                self.assertEqual(boot['profile'], 'generic')
                self.assertEqual(boot['panes'], [])
                self.assertTrue(any(shell['id'] == 'prompt' for shell in boot['shells']))
                self.assertEqual(load_layout(layout, root=ROOT).panes, [])
                base = f'http://127.0.0.1:{port}'
                headers = {'Origin': base, 'Content-Type': 'application/json', 'X-Termgrid-Token': boot['sessionToken']}
                payload = {'name': 'NewCmd', 'template': 'prompt', 'cwd': tmp, 'command': '', 'autoStart': False,
                           'workspaceId': boot['settings']['activeWorkspaceId'], 'revision': boot['revision']}
                req = Request(base + '/api/panes', data=json.dumps(payload).encode(), method='POST', headers=headers)
                with OPENER.open(req, timeout=10) as response:
                    created = json.load(response)['pane']
                self.assertNotEqual(created['id'], 'launcher')
                req = Request(base + f"/api/panes/{created['id']}/start", data=b'{}', method='POST', headers=headers)
                with OPENER.open(req, timeout=15) as response:
                    self.assertEqual(json.load(response)['pane']['status'], 'running')
                with OPENER.open(base + '/api/bootstrap', timeout=3) as response:
                    states = {pane['id']: pane['status'] for pane in json.load(response)['panes']}
                self.assertEqual(states[created['id']], 'running')
                self.assertEqual(original, (layout.read_bytes(), layout.stat().st_mtime_ns))
            finally:
                if process.poll() is None:
                    subprocess.run([sys.executable, '-m', 'backend.control', 'stop', '--force'], cwd=app, env=env,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
                try: process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill(); process.wait(timeout=5)

    def test_generic_shell_api_creates_starts_and_edits_without_restart(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            app = isolated_app(Path(tmp))
            port = free_port()
            layout = write_layout(Path(tmp), [{'workspace': 'Workspace', 'id': 'workspace', 'panes': []}],
                                  recipes=shell_recipes(), port=port)
            original = (layout.read_bytes(), layout.stat().st_mtime_ns)
            env = os.environ | {'TERMGRID_INSTANCE_CONFIG': str(layout)}
            process = subprocess.Popen([sys.executable, '-m', 'backend.service'], cwd=app, env=env,
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       creationflags=subprocess.CREATE_NO_WINDOW)
            base = f'http://127.0.0.1:{port}'
            try:
                deadline = time.monotonic() + 20
                while not ready(port) and time.monotonic() < deadline: time.sleep(.1)
                self.assertTrue(ready(port))
                with OPENER.open(base + '/api/bootstrap') as response: boot = json.load(response)
                self.assertTrue(any(shell['id'] == 'prompt' for shell in boot['shells']))
                headers = {'Origin': base, 'Content-Type': 'application/json', 'X-Termgrid-Token': boot['sessionToken']}
                def request(method, route, value):
                    req = Request(base + route, data=json.dumps(value).encode(), method=method, headers=headers)
                    with OPENER.open(req, timeout=15) as response: return json.load(response)
                options = {'name': 'TestShell', 'template': 'prompt', 'cwd': tmp,
                           'command': 'echo TERMGRID_API_PROBE', 'autoStart': True}
                created_response = request('POST', '/api/panes', options | {
                    'workspaceId': boot['settings']['activeWorkspaceId'], 'revision': boot['revision'],
                })
                created = created_response['pane']
                pane_id = created['id']
                self.assertEqual(created['status'], 'stopped')
                started = request('POST', f'/api/panes/{pane_id}/start', {})['pane']
                self.assertEqual(started['status'], 'running')
                updated_response = request('PUT', f'/api/panes/{pane_id}',
                                           options | {'name': 'UpdatedShell', 'revision': created_response['revision']})
                updated = updated_response['pane']
                self.assertEqual(updated['status'], 'running')
                self.assertEqual(updated['title'], 'UpdatedShell')
                self.assertEqual((layout.read_bytes(), layout.stat().st_mtime_ns), original)
                settings = updated_response['settings']
                settings['workspaces'][0]['name'] = 'Renamed workspace'
                request('PUT', '/api/settings', {'settings': settings, 'revision': updated_response['revision']})
                stopped = subprocess.run([sys.executable, '-m', 'backend.control', 'stop', '--force'], cwd=app, env=env,
                                         capture_output=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
                self.assertEqual(stopped.returncode, 0, stopped.stderr.decode(errors='replace'))
                process.wait(timeout=10)
                process = subprocess.Popen([sys.executable, '-m', 'backend.service'], cwd=app, env=env,
                                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                           creationflags=subprocess.CREATE_NO_WINDOW)
                deadline = time.monotonic() + 20
                while not ready(port) and time.monotonic() < deadline: time.sleep(.1)
                self.assertTrue(ready(port), 'Server should restart')
                with OPENER.open(base + '/api/bootstrap', timeout=3) as response: restored = json.load(response)
                self.assertEqual(restored['panes'], [])
                self.assertEqual(restored['settings']['workspaces'][0]['name'], 'Workspace')
                self.assertEqual(restored['settings']['workspaces'][0]['layout'], {})
                self.assertEqual((layout.read_bytes(), layout.stat().st_mtime_ns), original)
            finally:
                if process.poll() is None:
                    subprocess.run([sys.executable, '-m', 'backend.control', 'stop', '--force'], cwd=app, env=env,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
                try: process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill(); process.wait(timeout=5)

    def test_direct_service_start_cannot_bypass_single_instance(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            app = isolated_app(Path(tmp))
            processes, layouts = [], []
            try:
                ports = [free_port(), free_port()]
                while ports[1] == ports[0]: ports[1] = free_port()
                for profile, port in zip(('ai', 'generic'), ports, strict=True):
                    data = Path(tmp) / profile
                    data.mkdir()
                    layout = write_pane_layout(data, profile=profile, port=port)
                    layouts.append(layout)
                    env = os.environ | {'TERMGRID_INSTANCE_CONFIG': str(layout)}
                    processes.append(subprocess.Popen([sys.executable, '-m', 'backend.service'], cwd=app, env=env,
                                                      stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                                      creationflags=subprocess.CREATE_NO_WINDOW))
                    if profile == 'ai':
                        deadline = time.monotonic() + 15
                        while not ready(port) and time.monotonic() < deadline:
                            time.sleep(.1)
                        self.assertTrue(ready(port))
                self.assertNotEqual(0, processes[1].wait(timeout=10))
                self.assertFalse(ready(ports[1]))
                self.assertFalse(list((app / 'logs/runtime/generic').glob('.termgrid-control-*.json')))
                self.assertTrue(ready(ports[0]))
                result = subprocess.run([sys.executable, '-m', 'backend.control', 'stop', '--config', str(layouts[0])],
                                        cwd=app, capture_output=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
                self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
            finally:
                for process in processes:
                    if process.poll() is None:
                        process.kill()
                    try: process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill(); process.wait(timeout=5)
