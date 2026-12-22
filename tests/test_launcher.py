import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from backend import browser_window, launcher
from tests._test_paths import TEMP


class LauncherTests(unittest.TestCase):
    def test_window_opens_before_waiting_for_server(self):
        events = []
        splash = MagicMock(url='http://127.0.0.1:12345/nonce')
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            root = Path(directory)
            layout = SimpleNamespace(path=root / 'default.jsonc', profile='default', startup_cmd=())
            with (patch.object(launcher, 'app_root', return_value=root),
                  patch.object(launcher, 'InstanceLock'),
                  patch.object(launcher.Profile, 'find', side_effect=lambda: events.append('preflight')),
                  patch.object(launcher, 'StartupWindow', return_value=splash),
                  patch.object(launcher, 'open_app', side_effect=lambda *args: events.append('window')),
                  patch.object(launcher, 'start', side_effect=lambda *args, **kwargs: (
                      events.append('server') or SimpleNamespace(port=8791)))):
                self.assertEqual(launcher.main(layout), 0)
        self.assertEqual(events, ['preflight', 'window', 'server'])
        splash.ready.assert_called_once_with(8791)
        splash.close.assert_called_once()

    def test_host_routing_uses_one_service_and_skips_chrome_for_native_only(self):
        for hosts in (["chrome"], ["webview2"], ["chrome", "webview2", "webview2"], [None, "webview2"]):
            with self.subTest(hosts=hosts), tempfile.TemporaryDirectory(dir=TEMP) as directory:
                root = Path(directory)
                layout = SimpleNamespace(path=root / "start.jsonc", profile="test", startup_cmd=(),
                                         workspaces=[{"host": h} if h else {} for h in hosts])
                with (patch.object(launcher, "app_root", return_value=root),
                      patch.object(launcher, "InstanceLock"), patch.object(launcher.Profile, "find"),
                      patch.object(launcher, "StartupWindow"), patch.object(launcher, "open_app") as chrome,
                      patch.object(launcher, "desktop_executable", return_value="host.exe"),
                      patch.object(launcher, "open_desktop") as native,
                      patch.object(launcher, "start", return_value=SimpleNamespace(port=8791)) as start):
                    self.assertEqual(launcher.main(layout), 0)
                    start.assert_called_once()
                    self.assertEqual(chrome.call_count, int(any(h != "webview2" for h in hosts)))
                    if "webview2" in hosts:
                        native.assert_called_once_with("host.exe", 8791)
                    else:
                        native.assert_not_called()

    def test_does_not_open_browser_on_instance_conflict(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            root = Path(directory)
            layout = SimpleNamespace(path=root / 'default.jsonc', profile='default', startup_cmd=())
            with (patch.object(launcher, 'app_root', return_value=root),
                  patch.object(launcher, 'InstanceLock'),
                  patch.object(launcher.Profile, 'find', side_effect=RuntimeError('profile collision')),
                  patch("backend.error_report.report") as report,
                  patch.object(launcher, 'open_app') as open_app):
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

    def test_opens_app_with_separate_profile_and_maximized_window(self):
        startup = MagicMock()
        with (
            patch.object(browser_window, 'chrome_path', return_value='browser.exe'),
            patch.object(browser_window.subprocess, 'STARTUPINFO', return_value=startup),
            patch.object(browser_window.subprocess, 'Popen') as popen,
        ):
            browser_window.open_app('http://127.0.0.1:1234/', 'isolated profile')
        args, options = popen.call_args
        self.assertEqual(args[0][:3], ['browser.exe', '--app=http://127.0.0.1:1234/', '--user-data-dir=isolated profile'])
        self.assertIn('--start-maximized', args[0])
        self.assertEqual(startup.wShowWindow, 3)
        self.assertEqual(options['creationflags'], browser_window.subprocess.CREATE_NO_WINDOW)

    def test_invalid_override_is_reported_without_falling_back(self):
        with patch.dict(browser_window.os.environ, {'TERMGRID_BROWSER_PATH': 'not-a-browser'}):
            with self.assertRaisesRegex(RuntimeError, 'TERMGRID_BROWSER_PATH'):
                browser_window.chrome_path()

    def test_browser_path_can_be_discovered_from_registry(self):
        key = MagicMock()
        with (
            patch.dict(browser_window.os.environ, {}, clear=True),
            patch.object(browser_window.winreg, 'OpenKey', return_value=key),
            patch.object(browser_window.winreg, 'QueryValueEx', return_value=('found-browser.exe', 1)),
            patch.object(browser_window.Path, 'is_file', return_value=True),
        ):
            self.assertEqual(browser_window.chrome_path(), 'found-browser.exe')
