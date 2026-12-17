import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from backend import control
from backend.control import startup_failure, startup_log_details
from backend.instance import Profile
from backend.instance_lock import InstanceLock
from tests._test_paths import TEMP


class StartupDetailsTests(unittest.TestCase):
    def test_exited_and_timed_out_start_display_new_output(self):
        for exited in (True, False):
            with self.subTest(exited=exited), tempfile.TemporaryDirectory(dir=TEMP) as directory:
                root = Path(directory)
                profile = Profile(root, root / 'default.jsonc', 'fixture')
                path = root / 'data' / 'logs' / 'fixture' / 'termgrid.log'
                path.parent.mkdir(parents=True)
                path.write_text('previous run\n')
                child = Mock()
                child.poll.return_value = 1 if exited else None
                def launch(*args, path=path, child=child, **kwargs):
                    with path.open('ab') as stream:
                        stream.write(b'new failure\n')
                    return child
                ticks = iter([0, 1, 21])
                with (patch.object(control, 'app_root', return_value=root),
                      patch.object(Profile, 'find', return_value=None),
                      patch.object(control.Path, 'is_file', return_value=True),
                      patch.object(control.subprocess, 'Popen', side_effect=launch),
                      patch.object(control.time, 'monotonic', side_effect=ticks),
                      patch.object(control.time, 'sleep'), self.assertRaises(RuntimeError) as raised):
                    control.start_instance(profile)
                self.assertIn('new failure', str(raised.exception))
                self.assertNotIn('previous run', str(raised.exception))
                if exited:
                    child.terminate.assert_not_called()
                else:
                    child.terminate.assert_called_once_with()
                    child.wait.assert_called_once_with(timeout=5)

    def test_only_new_log_output_is_shown_and_ticket_redacted(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'termgrid.log'
            path.write_bytes(b'old secret\n')
            offset = path.stat().st_size
            with path.open('ab') as stream:
                stream.write(b'WebSocket /ws?ticket=secret HTTP\nRuntimeError: failure\n')
            text = str(startup_failure('exited', path, offset))
            self.assertIn(str(path.resolve()), text)
            self.assertIn('RuntimeError: failure', text)
            self.assertNotIn('old secret', text)
            self.assertNotIn('ticket=secret', text)
            self.assertIn('ticket=[redacted]', text)

    def test_empty_missing_and_long_output(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'termgrid.log'
            self.assertIn('Could not read', startup_log_details(path, 0))
            path.write_bytes(b'abc')
            self.assertIn('No new log output', startup_log_details(path, 3))
            path.write_bytes(b'x' * 13000 + b' secret-fragment\nlog end')
            text = startup_log_details(path, 0)
            self.assertIn('[Earlier output omitted]', text)
            self.assertTrue(text.endswith(' end'))
            self.assertNotIn('secret-fragment', text)
            self.assertLess(len(text), 12100)

    def test_sensitive_startup_fields_are_removed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'termgrid.log'
            path.write_text('Authorization: Bearer sentinel\nTERMGRID_BRIDGE_TOKEN=sentinel\n'
                            'X-Control-Token: sentinel\nCookie: session=sentinel\nOPENAI_API_KEY=sentinel')
            result = startup_log_details(path, 0)
            self.assertNotIn('sentinel', result)
            self.assertEqual(result.count('[redacted]'), 5)

    def test_conflicting_lock_reports_advisory_pid(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'lock'
            lock = InstanceLock(path)
            try:
                with self.assertRaisesRegex(RuntimeError, f'last recorded PID {os.getpid()}.*may be stale'):
                    InstanceLock(path)
            finally:
                lock.close()


if __name__ == '__main__':
    unittest.main()
