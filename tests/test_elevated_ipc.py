import _winapi
import importlib.util
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from backend.elevated_ipc import accept_helper, new_listener, receive, send
from backend.panes import Pane

WORKER = r'''
import os, sys
from backend.elevated_ipc import connect_to_parent, receive, send
connection = connect_to_parent(sys.argv[1], int(sys.argv[2]))
send(connection, {'type': 'ready', 'pid': os.getpid()})
frame = receive(connection)
send(connection, {'type': 'output', 'text': frame['text']})
connection.close()
'''

class ElevatedIpcTests(unittest.TestCase):
    def start_child(self, address, parent_pid=None):
        exe = getattr(sys, '_base_executable', sys.executable)
        return subprocess.Popen([exe, '-c', WORKER, address, str(parent_pid or os.getpid())],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=subprocess.CREATE_NO_WINDOW)
    def test_verified_process_roundtrip(self):
        address, listener = new_listener()
        child = self.start_child(address)
        try:
            connection = accept_helper(listener, child.pid, lambda: child.poll() is None)
            try:
                self.assertEqual(receive(connection), {'type': 'ready', 'pid': child.pid})
                send(connection, {'type': 'input', 'text': 'quoted & text'})
                self.assertEqual(receive(connection), {'type': 'output', 'text': 'quoted & text'})
            finally:
                connection.close()
            self.assertEqual(child.wait(timeout=5), 0)
        finally:
            if child.poll() is None:
                child.kill(); child.wait()
            listener.close()
    def test_rejects_wrong_client_process(self):
        address, listener = new_listener()
        child = self.start_child(address)
        try:
            with self.assertRaises(PermissionError):
                accept_helper(listener, child.pid + 1, lambda: child.poll() is None)
            child.wait(timeout=5)
        finally:
            if child.poll() is None:
                child.kill(); child.wait()
            listener.close()
    def test_rejects_wrong_server_process(self):
        address, listener = new_listener()
        child = self.start_child(address, os.getpid() + 1)
        try:
            connection = accept_helper(listener, child.pid, lambda: child.poll() is None, timeout=2)
            with self.assertRaises((EOFError, OSError)):
                receive(connection)
            connection.close()
            self.assertNotEqual(child.wait(timeout=5), 0)
        finally:
            if child.poll() is None:
                child.kill(); child.wait()
            listener.close()
    def test_unconnected_pipe_times_out(self):
        _, listener = new_listener()
        with self.assertRaises(TimeoutError):
            accept_helper(listener, os.getpid(), lambda: True, timeout=0.2)
    def test_incompatible_listener_fails_closed(self):
        class IncompatibleListener:
            closed = False
            def close(self):
                self.closed = True
        listener = IncompatibleListener()
        with self.assertRaisesRegex(RuntimeError, 'Unsupported Python'):
            accept_helper(listener, os.getpid(), lambda: True)
        self.assertTrue(listener.closed)
    def test_elevation_failure_does_not_run_regular_shell(self):
        pane = Pane({'id': 'test', 'title': 'test', 'role': 'shell', 'shellType': 'cmd',
                     'elevated': True, 'command': ['cmd.exe'], 'cwd': os.getcwd()}, None)
        with patch('backend.elevated_process.ElevatedProcess', side_effect=RuntimeError('declined')):
            with self.assertRaisesRegex(RuntimeError, 'declined'):
                pane.start()
        self.assertIsNone(pane.process)
        self.assertFalse(pane.snapshot()['administrator'])

    def test_uac_decline_is_reported(self):
        from backend import elevated_process
        with (patch.object(elevated_process.shell, 'ShellExecuteExW', return_value=0),
              patch.object(elevated_process.ctypes, 'get_last_error', return_value=1223),
              patch.object(elevated_process.importlib.util, 'find_spec', return_value=SimpleNamespace(origin=str(Path(__file__).resolve()))),
              patch.object(elevated_process.ole, 'CoInitializeEx', return_value=0),
              patch.object(elevated_process.ole, 'CoUninitialize')):
            with self.assertRaisesRegex(RuntimeError, 'declined'):
                elevated_process.launch_helper('unused')

    def test_manual_test_reports_acceptance_and_refusal(self):
        spec = importlib.util.spec_from_file_location('manual_elevated', Path(__file__).with_name('manual_elevated.py'))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        class FakeProcess:
            def __init__(self):
                self.lines = iter(['\x1b]0;console title\x1b\\TERMGRID_ADMIN_TRUE\r\n'])
            def read(self, _size):
                try:
                    return next(self.lines)
                except StopIteration:
                    raise EOFError from None
            def close(self, force=False):
                pass
            def isalive(self):
                return False
        with patch.object(sys, 'argv', ['manual_elevated.py', 'approve', '--shell', 'cmd']), patch.object(module, 'ElevatedProcess', return_value=FakeProcess()):
            module.main()
        with patch.object(sys, 'argv', ['manual_elevated.py', 'decline', '--shell', 'cmd']), patch.object(module, 'refusal_test_unavailable', return_value=None), patch.object(module, 'ElevatedProcess', side_effect=RuntimeError('Administrator permission was declined')):
            module.main()
        with patch.object(sys, 'argv', ['manual_elevated.py', 'decline', '--shell', 'cmd']), patch.object(module, 'refusal_test_unavailable', return_value='No UAC prompt is configured.'), patch.object(module, 'ElevatedProcess') as launch:
            with self.assertRaisesRegex(SystemExit, 'SKIPPED'):
                module.main()
            launch.assert_not_called()

    @unittest.skipUnless(importlib.util.find_spec('winpty'), 'pywinpty is required for the ConPTY round-trip')
    def test_helper_pty_roundtrip_without_uac(self):
        from backend.elevated_helper import require_elevation
        from backend.elevated_process import ElevatedProcess
        try:
            require_elevation()
        except PermissionError:
            pass
        else:
            self.skipTest('normal-token assertion requires a non-elevated test process')
        powershell = shutil.which('powershell.exe')
        if not powershell:
            self.skipTest('PowerShell is required to verify the shell token')
        children = []
        def launch(address):
            exe = getattr(sys, '_base_executable', sys.executable)
            package = str(Path(importlib.util.find_spec('winpty').origin).parent.parent)
            script = str(Path(__file__).with_name('elevated_helper_fixture.py'))
            child = subprocess.Popen([exe, script, address, package, str(os.getpid())],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     creationflags=subprocess.CREATE_NO_WINDOW)
            children.append(child)
            current = _winapi.GetCurrentProcess()
            return _winapi.DuplicateHandle(current, child._handle, current, 0, False, _winapi.DUPLICATE_SAME_ACCESS)
        definition = {'command': [os.environ['COMSPEC'], '/d', '/q', '/k'], 'cwd': os.getcwd()}
        try:
            with patch('backend.elevated_process.launch_helper', side_effect=launch):
                process = ElevatedProcess(definition, os.environ.copy())
            output = queue.Queue()
            def read():
                try:
                    while True:
                        output.put(process.read(4096))
                except EOFError:
                    pass
            threading.Thread(target=read, daemon=True).start()
            process.write('echo termgrid_admin_roundtrip\r')
            text = ''
            while 'termgrid_admin_roundtrip' not in text:
                text += output.get(timeout=10)
            expression = ("$p=[Security.Principal.WindowsPrincipal]"
                          "[Security.Principal.WindowsIdentity]::GetCurrent();"
                          "'TERMGRID_NORMAL_TOKEN=' + $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)")
            process.write(subprocess.list2cmdline([powershell, '-NoProfile', '-Command', expression]) + '\r')
            text = ''
            while True:
                plain = re.sub(r'\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)', '', text)
                plain = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', plain)
                if re.search(r'(?m)^TERMGRID_NORMAL_TOKEN=False\s*$', plain):
                    break
                try:
                    text += output.get(timeout=10)
                except queue.Empty:
                    self.fail(f'Normal token check did not finish: {text!r}')
            process.setwinsize(25, 80)
            process.close(force=True)
            self.assertEqual(children[0].wait(timeout=10), 0)
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill(); child.wait()

if __name__ == '__main__':
    unittest.main()
