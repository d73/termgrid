"""Exercise profile discovery and port claims across hidden Windows processes."""

import json
import os
import socket
import subprocess
import sys
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

from tests._test_paths import TEMP
from tests.layout_fixture import RetryTemporaryDirectory, isolated_app


OPENER = build_opener(ProxyHandler({}))


def exclusive_socket(port=0):
    sock = socket.socket()
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind(('127.0.0.1', port))
        return sock
    except OSError:
        sock.close()
        raise


@unittest.skipUnless(os.name == 'nt' and os.environ.get('TERMGRID_TEST_DESKTOP'),
                     'run on the isolated Windows desktop')
class ProfilePortTests(unittest.TestCase):
    def setUp(self):
        scratch = Path(self.enterContext(RetryTemporaryDirectory(prefix='profile-ports-', dir=TEMP)))
        self.root = isolated_app(scratch)
        config = self.root / 'config'
        self.low, self.high = self.reserve_port_pair()
        (config / 'default.jsonc').write_text(
            f'// Disposable loopback range\n'
            f'{{"min_port": {self.low}, "max_port": {self.high}, "settings": {{}}, "pane_templates": {{}}}}',
            encoding='utf-8',
        )
        self.env = os.environ.copy()
        for key in ('TERMGRID_PROFILE', 'TERMGRID_PORT', 'TERMGRID_DATA_DIR', 'TERMGRID_INSTANCE_CONFIG',
                    'TERMGRID_LAUNCH_CONFIG', 'TERMGRID_BACKGROUND', 'TERMGRID_STATIC_DIR'):
            self.env.pop(key, None)
        self.env.update(PYTHONDONTWRITEBYTECODE='1', TMP=str(self.root), TEMP=str(self.root))
        self.layouts = []
        self.addCleanup(self.stop_remaining_instances)

    def reserve_port_pair(self):
        for _ in range(32):
            with ExitStack() as sockets:
                low = sockets.enter_context(exclusive_socket()).getsockname()[1]
                if low == 65535:
                    continue
                try:
                    sockets.enter_context(exclusive_socket(low + 1))
                except OSError:
                    continue
                return low, low + 1
        self.fail('Could not find two adjacent disposable loopback ports')

    def layout(self, name, *, profile=None, port=None):
        path = self.root / (name + '.jsonc')
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = {'profile': profile or path.stem, 'keep_running_without_browser': True,
               'workspaces': [{'workspace': 'Fixture', 'panes': []}]}
        if port is not None:
            raw['port'] = port
        path.write_text(json.dumps(raw), encoding='utf-8')
        self.layouts.append((path, raw['profile']))
        return path

    def command(self, action, path):
        return ['backend.control', action, '--config', str(path)]

    def run_control(self, action, path):
        return subprocess.run(
            [sys.executable, '-B', '-m', *self.command(action, path)], cwd=self.root, env=self.env,
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=35,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )

    def stop_remaining_instances(self):
        for path, profile in reversed(self.layouts):
            data = self.root / 'data' / profile
            for record in data.glob('.termgrid-control-*.json'):
                owner = json.loads(record.read_text(encoding='utf-8'))
                if Path(owner['layoutPath']) == path:
                    self.assert_success(self.run_control('stop', path))
                    break

    def assert_success(self, result):
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    def race_starts(self, *layouts):
        barrier = self.root / 'launch-barrier'
        driver = ('import runpy, sys, time\nfrom pathlib import Path\n'
                  'gate = Path(sys.argv.pop(1))\n'
                  'until = time.monotonic() + 10\n'
                  'while not gate.exists() and time.monotonic() < until:\n    time.sleep(.01)\n'
                  'if not gate.exists():\n    raise RuntimeError("start barrier timed out")\n'
                  'runpy.run_module("backend.control", run_name="__main__", alter_sys=True)\n')
        processes = []
        try:
            for layout in layouts:
                processes.append(subprocess.Popen(
                    [sys.executable, '-B', '-c', driver, str(barrier), 'start', '--config', str(layout)],
                    cwd=self.root, env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT, text=True, creationflags=subprocess.CREATE_NO_WINDOW,
                ))
            barrier.touch()
            for process in processes:
                output, _ = process.communicate(timeout=35)
                self.assertEqual(0, process.returncode, output)
        finally:
            for process in processes:
                if process.poll() is None:
                    process.kill()
                    process.communicate(timeout=5)
            barrier.unlink(missing_ok=True)

    def live_record(self, profile, layout):
        data = self.root / 'data' / profile
        live = []
        for path in data.glob('.termgrid-control-*.json'):
            try:
                record = json.loads(path.read_text(encoding='utf-8'))
                port = int(path.stem.rsplit('-', 1)[-1])
                request = Request(f'http://127.0.0.1:{port}/api/control/status',
                                  headers={'X-Control-Token': record['token']})
                with OPENER.open(request, timeout=0.5) as stream:
                    status = json.load(stream)
                if status['instanceId'] == record['instanceId'] and Path(record['layoutPath']) == layout:
                    live.append((port, status['instanceId']))
            except (OSError, ValueError, KeyError):
                continue
        self.assertEqual(1, len(live), f'Expected one authenticated instance for {profile}')
        return live[0]

    def test_different_profiles_racing_use_distinct_exclusive_ports(self):
        first, second = self.layout('first'), self.layout('second')
        self.race_starts(first, second)
        first_record = self.live_record('first', first)
        second_record = self.live_record('second', second)
        self.assertEqual({self.low, self.high}, {first_record[0], second_record[0]})
        for port, _ in (first_record, second_record):
            with socket.socket() as contender:
                contender.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                with self.assertRaises(OSError):
                    contender.bind(('127.0.0.1', port))
        self.assert_success(self.run_control('status', second))
        self.assert_success(self.run_control('stop', first))
        self.assertEqual(second_record, self.live_record('second', second))

    def test_same_layout_reuses_owner_and_case_only_profile_cannot_steal_it(self):
        first = self.layout('first/owner', profile='RaceProfile')
        second = self.layout('second/owner', profile='raceprofile')
        self.race_starts(first, first)
        owned = self.live_record('RaceProfile', first)
        result = self.run_control('start', second)
        self.assertNotEqual(0, result.returncode)
        message = (result.stdout + result.stderr).casefold()
        self.assertIn(str(first).casefold(), message)
        self.assertIn(str(second).casefold(), message)
        self.assertEqual(owned, self.live_record('RaceProfile', first))

    def test_exhaustion_and_fixed_collision_leave_other_listeners_untouched(self):
        fixed = self.layout('fixed', port=self.low)
        automatic = self.layout('automatic')
        with exclusive_socket(self.low) as low_sock:
            low_sock.listen()
            result = self.run_control('start', fixed)
            self.assertNotEqual(0, result.returncode)
            self.assertIn(str(self.low), result.stdout + result.stderr)
            self.assertFalse(list((self.root / 'data' / 'fixed').glob('.termgrid-control-*.json')))
            with exclusive_socket(self.high) as high_sock:
                high_sock.listen()
                result = self.run_control('start', automatic)
                self.assertNotEqual(0, result.returncode)
                message = result.stdout + result.stderr
                for marker in ('automatic', str(self.low), str(self.high)):
                    self.assertIn(marker, message)
                self.assertFalse(list((self.root / 'data' / 'automatic').glob('.termgrid-control-*.json')))
                with socket.create_connection(('127.0.0.1', self.low), timeout=1), \
                     socket.create_connection(('127.0.0.1', self.high), timeout=1):
                    pass
            self.assert_success(self.run_control('start', automatic))
            self.assertEqual(self.high, self.live_record('automatic', automatic)[0])

    def test_killed_service_leaves_recoverable_stale_record(self):
        layout = self.layout('crash')
        service_log = self.root / 'crash-test.log'
        with service_log.open('w+b') as output:
            process = subprocess.Popen(
                [sys.executable, '-B', '-m', 'backend.service'], cwd=self.root,
                env=self.env | {'TERMGRID_INSTANCE_CONFIG': str(layout)}, stdin=subprocess.DEVNULL,
                stdout=output, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW,
            )
            try:
                deadline = time.monotonic() + 12
                while True:
                    try:
                        port, previous = self.live_record('crash', layout)
                        break
                    except AssertionError:
                        if process.poll() is not None or time.monotonic() >= deadline:
                            self.fail(service_log.read_text(encoding='utf-8', errors='replace'))
                    time.sleep(0.05)
            finally:
                if process.poll() is None:
                    process.kill()
                process.wait(timeout=5)
        stale = self.root / 'data' / 'crash' / f'.termgrid-control-{port}.json'
        self.assertTrue(stale.is_file())
        self.assert_success(self.run_control('start', layout))
        self.assertNotEqual(previous, self.live_record('crash', layout)[1])
        self.assert_success(self.run_control('status', layout))

    def test_restart_discovers_and_prefers_the_previous_automatic_port(self):
        layout = self.layout('restart')
        with exclusive_socket(self.low):
            self.assert_success(self.run_control('start', layout))
            previous_port, previous_instance = self.live_record('restart', layout)
            self.assertEqual(self.high, previous_port)
        self.assert_success(self.run_control('restart', layout))
        port, instance = self.live_record('restart', layout)
        self.assertEqual(previous_port, port)
        self.assertNotEqual(previous_instance, instance)
        self.assert_success(self.run_control('stop', layout))
        self.assert_success(self.run_control('start', layout))
        self.assertNotEqual(instance, self.live_record('restart', layout)[1])

    def test_legacy_generic_instance_is_reported_and_its_data_stays_in_place(self):
        legacy = self.layout('generic')
        default = self.layout('default')
        self.assert_success(self.run_control('start', legacy))
        legacy_port, _ = self.live_record('generic', legacy)
        marker = self.root / 'data' / 'generic' / 'retained-state'
        marker.write_text('fixture profile data', encoding='utf-8')

        result = self.run_control('start', default)
        self.assertNotEqual(0, result.returncode)
        message = result.stdout + result.stderr
        for detail in (str(legacy), str(legacy_port), 'stop'):
            self.assertIn(detail, message)
        self.assertFalse(list((self.root / 'data' / 'default').glob('.termgrid-control-*.json')))
        self.assert_success(self.run_control('stop', default))
        self.assert_success(self.run_control('start', default))
        self.live_record('default', default)
        self.assertEqual('fixture profile data', marker.read_text(encoding='utf-8'))
