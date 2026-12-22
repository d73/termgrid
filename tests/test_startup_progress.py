"""Test the private startup channel and isolated service gate."""
import io
import json
import os
import queue
import site
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import control, launcher
from backend.instance import Profile
from backend.layout_config import load_layout
from tests._test_paths import ROOT, TEMP
from tests.layout_fixture import RetryTemporaryDirectory, isolated_app, write_layout
from tests.test_profile_isolation import free_port


class StartupProgressTests(unittest.TestCase):
    def test_reader_rejects_untrusted_records_and_extra_fields(self):
        received = []
        stream = io.BytesIO(
            b"sync:started\nsync:passed:foreign\n" + b"x" * 200
            + b"sync:passed\nsync:unknown\nsync:passed\nservice:started\n"
        )
        control.read_startup_events(stream, lambda *event: received.append(event))
        self.assertEqual(received, [('sync', 'started'), ('sync', 'passed'), ('service', 'started')])
        control.read_startup_events(io.BytesIO(b''), lambda *event: received.append(event))
        self.assertEqual(received[-1], ('status', 'unavailable'))

    def test_blocked_producer_has_a_bounded_queue_and_does_not_block_the_caller(self):
        consumer_arrived = threading.Event()
        release_consumer = threading.Event()

        def blocking_write(*_):
            consumer_arrived.set()
            release_consumer.wait(3)
            raise BrokenPipeError

        done = threading.Event()
        with (patch.object(control, 'open_progress_input', return_value=42),
              patch.object(control.os, 'write', side_effect=blocking_write),
              patch.object(control.os, 'close', side_effect=lambda _: done.set())):
            startup = control.ServiceStartupEvents()
            try:
                startup.report('sync', 'started')
                self.assertTrue(consumer_arrived.wait(2))
                for _ in range(40):
                    startup.report('sync', 'passed')
                startup.close()
                self.assertEqual(startup.queue.qsize(), startup.queue.maxsize)
                self.assertFalse(done.is_set())
            finally:
                release_consumer.set()
            self.assertTrue(done.wait(2))

    @unittest.skipUnless(os.name == 'nt', "the startup pipe uses the Windows standard input slot")
    def test_child_detaches_before_a_descendant_starts(self):
        reader, writer = os.pipe()
        runtime = Path(sys._base_executable).with_name('pythonw.exe')
        code = """
import ctypes, msvcrt, os, subprocess, sys
from backend.control import ServiceStartupEvents
startup = ServiceStartupEvents()
assert startup.queue is not None
assert not os.get_handle_inheritable(msvcrt.get_osfhandle(0))
startup.report('service', 'started')
startup.close()
child = subprocess.Popen([sys.executable, '-B', '-c', 'import time; time.sleep(1.5)'],
                         stdin=subprocess.DEVNULL, close_fds=False, creationflags=subprocess.CREATE_NO_WINDOW)
child.wait()
"""
        receipts = queue.Queue()

        def drain():
            with os.fdopen(reader, 'rb') as stream:
                receipts.put(stream.readline())
                receipts.put(stream.read())

        thread = threading.Thread(target=drain, daemon=True)
        thread.start()
        with os.fdopen(writer, 'wb') as slot:
            process = subprocess.Popen(
                [str(runtime), '-B', '-c', code], cwd=ROOT, stdin=slot, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, close_fds=True, creationflags=subprocess.CREATE_NO_WINDOW,
                startupinfo=subprocess.STARTUPINFO(lpAttributeList={'handle_list': []}),
            )
        try:
            self.assertEqual(receipts.get(timeout=4), b'service:started\n')
            self.assertEqual(receipts.get(timeout=1), b'')
            self.assertIsNone(process.poll(), 'the descendant must still be running when the pipe closes')
            _, stderr = process.communicate(timeout=5)
            self.assertEqual(process.returncode, 0, stderr)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()

    @unittest.skipUnless(os.environ.get('TERMGRID_TEST_CONPTY') == '1', "opt-in hidden ConPTY test")
    def test_real_pane_does_not_keep_the_startup_writer_open(self):
        code = '''
import asyncio, sys
from backend.control import ServiceStartupEvents
from backend.panes import Pane

async def main():
    events = ServiceStartupEvents()
    assert events.queue is not None
    pane = Pane({
        "id": "fixture", "title": "Fixture", "role": "shell",
        "command": [sys.executable.replace("pythonw.exe", "python.exe"), "-c",
                    "import time; time.sleep(8)"],
        "cwd": ".",
    }, asyncio.get_running_loop())
    pane.start()
    try:
        assert pane.process.isalive()
        events.report("service", "started")
        events.close()
        await asyncio.sleep(1.8)
        assert pane.process.isalive()
    finally:
        pane.stop()

asyncio.run(main())
'''
        reader, writer = os.pipe()
        env = os.environ | {'PYTHONPATH': os.pathsep.join([str(ROOT), *site.getsitepackages()])}
        runtime = Path(sys._base_executable).with_name('pythonw.exe')
        receipts = queue.Queue()

        def drain():
            with os.fdopen(reader, 'rb') as stream:
                receipts.put(stream.readline())
                receipts.put(stream.read())

        threading.Thread(target=drain, daemon=True).start()
        with os.fdopen(writer, 'wb') as slot:
            process = subprocess.Popen(
                [str(runtime), '-B', '-c', code], cwd=ROOT, env=env, stdin=slot,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, close_fds=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
                startupinfo=subprocess.STARTUPINFO(lpAttributeList={'handle_list': []}),
            )
        try:
            self.assertEqual(receipts.get(timeout=8), b'service:started\n')
            self.assertEqual(receipts.get(timeout=1), b'')
            self.assertIsNone(process.poll(), 'the pane and service must still be running when the pipe closes')
            _, stderr = process.communicate(timeout=10)
            self.assertEqual(process.returncode, 0, stderr)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()

    @unittest.skipUnless(os.name == 'nt' and os.environ.get('TERMGRID_TEST_CONPTY') == '1',
                         "opt-in hidden ConPTY test")
    def test_picker_context_is_not_inherited_by_service_or_pane(self):
        with RetryTemporaryDirectory(prefix='termgrid-picker-context-', dir=TEMP) as directory:
            parent = Path(directory)
            root = isolated_app(parent)
            expected_context = '1234:5678'
            service_receipt = parent / 'service-environment'
            pane_receipt = parent / 'pane-environment'
            key = launcher.PICKER_CONTEXT

            # Record presence only, before the fixture service has changed its environment.
            service = root / 'backend' / 'service.py'
            source = service.read_text(encoding='utf-8')
            entry = 'if __name__ == "__main__":\n'
            self.assertEqual(source.count(entry), 1)
            probe = "    from pathlib import Path\n"
            probe += f"    Path({str(service_receipt)!r}).write_text(str({key!r} in os.environ), encoding='utf-8')\n"
            service.write_text(source.replace(entry, entry + probe), encoding='utf-8')

            pane = parent / 'pane_probe.py'
            pane.write_text(
                "import os\nfrom pathlib import Path\n"
                f"Path({str(pane_receipt)!r}).write_text(str({key!r} in os.environ), encoding='utf-8')\n",
                encoding='utf-8',
            )
            path = write_layout(
                parent, [{'workspace': 'Test', 'panes': ['envprobe']}],
                recipes={'envprobe': {'executable': sys.executable, 'args': ['-B', str(pane)],
                                      'cwd': str(parent), 'autoStart': True}},
                port=free_port(), keep_running=True,
            )
            layout = load_layout(path, root=root)
            profile = Profile.for_launch(root, layout)
            with (
                patch.dict(os.environ, {key: expected_context}),
                patch.object(launcher, 'app_root', return_value=root),
                patch.object(control, 'app_root', return_value=root),
                patch.object(launcher, 'desktop_executable', return_value='host.exe'),
                patch.object(launcher, 'open_desktop'),
                patch.object(launcher, 'picker_notifier', return_value=None) as notify,
            ):
                try:
                    self.assertEqual(launcher.main(layout), 0)
                    notify.assert_called_once_with(expected_context)
                    self.assertNotIn(key, os.environ)
                    self.assertEqual(service_receipt.read_text(encoding='utf-8'), 'False')
                    deadline = time.monotonic() + 8
                    observed = ''
                    while not observed and time.monotonic() < deadline:
                        if pane_receipt.is_file():
                            observed = pane_receipt.read_text(encoding='utf-8')
                        if not observed:
                            time.sleep(0.05)
                    self.assertEqual(observed, 'False', 'the pane inherited the picker value or did not start')
                finally:
                    control.stop(profile, force=True)

    @unittest.skipUnless(os.name == 'nt', "the launcher starts pythonw.exe")
    def test_isolated_service_reports_hook_failure_and_warm_reuse(self):
        with RetryTemporaryDirectory(prefix='termgrid-progress-', dir=TEMP) as directory:
            parent = Path(directory)
            root = isolated_app(parent)
            hook = root / 'fixture_hook.py'
            hook.write_text("import sys; print('private sentinel'); sys.exit(7)", encoding='utf-8')
            layout = write_layout(parent, [{'workspace': 'Test', 'panes': []}],
                                  port=free_port(), keep_running=True)
            raw = json.loads(layout.read_text(encoding='utf-8').split('\n', 1)[1])
            raw['startup_cmd'] = [sys.executable, hook.name]
            layout.write_text(json.dumps(raw), encoding='utf-8')
            events = queue.Queue()

            def report(*event):
                events.put(event)

            with patch.object(control, 'app_root', return_value=root):
                profile = Profile.for_launch(root, load_layout(layout, root=root))
                with self.assertRaisesRegex(RuntimeError, 'exited with code 7'):
                    control.start(profile, on_startup_event=report)
                self.assertEqual(events.get(timeout=3), ('sync', 'started'))
                self.assertEqual(events.get(timeout=3), ('sync', 'failed'))
                self.assertIsNone(profile.find())
                hook.write_text("pass", encoding='utf-8')
                try:
                    running = control.start(profile, on_startup_event=report)
                    self.assertEqual([events.get(timeout=3) for _ in range(3)],
                                     [('sync', 'started'), ('sync', 'passed'), ('service', 'started')])
                    self.assertEqual(control.start(profile, on_startup_event=report).instance_id,
                                     running.instance_id)
                    self.assertTrue(events.empty())
                finally:
                    control.stop(profile, force=True)
