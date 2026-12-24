import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from backend import launcher
from tests._test_paths import TEMP


class LauncherTests(unittest.TestCase):
    def test_every_profile_opens_one_webview_and_notifies_picker(self):
        for hosts in ([], [None], ["chrome"], ["webview2"], ["chrome", "webview2", "webview2"], [None, "webview2"]):
            with self.subTest(hosts=hosts), tempfile.TemporaryDirectory(dir=TEMP) as directory:
                root = Path(directory)
                layout = SimpleNamespace(path=root / "start.jsonc", profile="test", startup_cmd=(),
                                         workspaces=[{"host": h} if h else {} for h in hosts])
                with (patch.object(launcher, "app_root", return_value=root),
                      patch.object(launcher, "InstanceLock"), patch.object(launcher.Profile, "find"),
                      patch.object(launcher, "picker_notifier", return_value=MagicMock()) as picker,
                      patch.object(launcher, "desktop_executable", return_value="host.exe"),
                      patch.object(launcher, "open_desktop") as native,
                      patch.object(launcher, "report_endpoint", side_effect=lambda _: native.assert_called_once()) as report,
                      patch.object(launcher, "start", return_value=SimpleNamespace(port=8791)) as start):
                    self.assertEqual(launcher.main(layout), 0)
                    start.assert_called_once()
                    native.assert_called_once_with("host.exe", 8791)
                    report.assert_called_once()
                    picker.return_value.assert_called_once_with()

    def test_missing_host_reports_build_instructions_before_start(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            root = Path(directory)
            layout = SimpleNamespace(path=root / 'default.jsonc', profile='default', startup_cmd=())
            with (patch.object(launcher, 'app_root', return_value=root),
                  patch.object(launcher, 'InstanceLock'), patch.object(launcher.Profile, 'find'),
                  patch("backend.error_report.report") as report, patch.object(launcher, 'start') as start):
                self.assertEqual(launcher.main(layout), 1)
                start.assert_not_called()
                self.assertIn('dotnet build desktop', report.call_args.args[0])

    def test_does_not_open_browser_on_instance_conflict(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            root = Path(directory)
            layout = SimpleNamespace(path=root / 'default.jsonc', profile='default', startup_cmd=())
            with (patch.object(launcher, 'app_root', return_value=root),
                  patch.object(launcher, 'InstanceLock'),
                  patch.object(launcher.Profile, 'find', side_effect=RuntimeError('profile collision')),
                  patch("backend.error_report.report") as report,
                  patch.object(launcher, 'open_desktop') as open_app):
                self.assertEqual(launcher.main(layout), 1)
        open_app.assert_not_called()
        report.assert_called_once_with("TermGrid launch failed:\n\tprofile collision")

    def test_startup_window_rejects_foreign_events_and_only_exposes_sanitized_state(self):
        notify = MagicMock()
        window = launcher.StartupWindow('fixture', notify_picker=notify, sync_expected=True)
        try:
            with urlopen(window.url) as response:
                self.assertIn(b'Starting TermGrid', response.read())
            self.assertFalse(window.delivered.is_set())
            notify.assert_not_called()
            with self.assertRaises(HTTPError) as error:
                urlopen(window.url + 'snapshot', data=b'evil')
            self.assertIn(error.exception.code, (405, 501))
            with self.assertRaises(HTTPError) as error:
                urlopen(Request(window.url + 'snapshot', headers={'Host': 'foreign'}))
            self.assertEqual(error.exception.code, 403)
            with self.assertRaises(HTTPError) as error:
                urlopen(window.url.replace(window.attempt, 'other') + 'snapshot')
            self.assertEqual(error.exception.code, 404)
            self.assertFalse(window.report('foreign', 'sync', 'passed'))
            self.assertFalse(window.report(window.attempt, 'sync', 'raw private detail'))
            self.assertFalse(window.report(window.attempt, 'service', 'started'))
            self.assertTrue(window.report(window.attempt, 'sync', 'started'))
            self.assertTrue(window.report(window.attempt, 'sync', 'timeout'))
            window.failed()
            with urlopen(window.url + 'snapshot') as response:
                body = json.load(response)
                self.assertEqual(response.headers['Cache-Control'], 'no-store')
            self.assertEqual(body['profile'], 'fixture')
            self.assertEqual(body['state'], 'failed')
            self.assertIsNone(body['target'])
            self.assertEqual([(entry['stage'], entry['outcome']) for entry in body['events']],
                             [('rules', 'passed'), ('chatroom', 'passed'), ('sync', 'started'), ('sync', 'timeout')])
            self.assertEqual([entry['sequence'] for entry in body['events']], [1, 2, 3, 4])
            self.assertTrue(window.delivered.wait(1))
            notify.assert_called_once()
        finally:
            window.close()

    def test_warm_reuse_reveals_grid_without_replaying_sync(self):
        window = launcher.StartupWindow('fixture', sync_expected=True)
        try:
            window.ready(8791)
            with urlopen(window.url + 'snapshot') as response:
                body = json.load(response)
            self.assertEqual(body['events'], [])
            self.assertEqual(body['target'], 'http://127.0.0.1:8791/')
        finally:
            window.close()

    def test_busy_range_uses_free_port_without_probing_or_killing_owner(self):
        import socket
        from backend.ports import claim_port

        with socket.socket() as busy, patch("backend.ports.windows_port_owners") as inspect:
            busy.bind(("127.0.0.1", 0))
            busy.listen()
            port = busy.getsockname()[1]
            with claim_port("team", "layout", fixed=None, minimum=port, maximum=port,
                            dynamic_fallback=True) as fresh:
                self.assertNotEqual(port, fresh.getsockname()[1])
                self.assertEqual(port, busy.getsockname()[1])
                inspect.assert_not_called()

    def test_window_retry_reuses_same_server(self):
        with (patch.object(launcher.subprocess, "Popen") as spawn,
              patch.object(launcher._winapi, "WaitForMultipleObjects", side_effect=[1, 0])):
            host = "versions/test/host.exe"
            launcher.open_desktop(host, 18791)
            self.assertEqual([call.args[0] for call in spawn.call_args_list], [[host, "18791"]] * 2)
            self.assertNotEqual(*(call.kwargs["env"]["DTU_WINDOW_READY"] for call in spawn.call_args_list))

    def test_builder_uses_native_host_with_separate_mode(self):
        with patch.object(launcher.subprocess, "Popen") as launch:
            launcher.open_desktop("host.exe", 18791, builder=True)
            self.assertEqual(launch.call_args.args[0], ["host.exe", "18791", "--builder"])
