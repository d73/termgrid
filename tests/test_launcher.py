import unittest
import tempfile
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, build_opener
from unittest.mock import MagicMock, patch

from backend import launcher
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
                  patch.object(launcher, 'start', side_effect=lambda *args: (
                      events.append('server') or SimpleNamespace(port=8791)))):
                self.assertEqual(launcher.main(layout), 0)
        self.assertEqual(events, ['preflight', 'window', 'server'])
        self.assertEqual(splash.state, 'ready')
        self.assertEqual('http://127.0.0.1:8791/', splash.target)
        splash.close.assert_called_once()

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

    def test_startup_window_only_redirects_after_ready_and_displays_failures(self):
        class NoRedirect(HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None
        opener = build_opener(NoRedirect())
        window = launcher.StartupWindow()
        window.target = 'http://127.0.0.1:8791/'
        try:
            send_header = launcher.BaseHTTPRequestHandler.send_header

            def mark_ready_while_sending(handler, name, value):
                if name == 'Content-Length':
                    window.state = 'ready'
                return send_header(handler, name, value)

            with patch.object(launcher.BaseHTTPRequestHandler, 'send_header', mark_ready_while_sending):
                with opener.open(window.url) as response:
                    body = response.read()
            self.assertIn(b'Starting TermGrid', body)
            self.assertIn(b'http-equiv="refresh"', body)
            self.assertFalse(window.delivered.wait(0.1))
            window.state = 'failed'
            window.error = '<failure>'
            with opener.open(window.url) as response:
                self.assertIn(b'&lt;failure&gt;', response.read())
            window.state = 'ready'
            with self.assertRaises(HTTPError) as result:
                opener.open(window.url)
            self.assertEqual(result.exception.code, 302)
            self.assertEqual(result.exception.headers['Location'], 'http://127.0.0.1:8791/')
        finally:
            window.close()

    def test_opens_app_with_separate_profile_and_maximized_window(self):
        startup = MagicMock()
        with (
            patch.object(launcher, 'chrome_path', return_value='browser.exe'),
            patch.object(launcher.subprocess, 'STARTUPINFO', return_value=startup),
            patch.object(launcher.subprocess, 'Popen') as popen,
        ):
            launcher.open_app('http://127.0.0.1:1234/', 'isolated profile')
        args, options = popen.call_args
        self.assertEqual(args[0][:3], ['browser.exe', '--app=http://127.0.0.1:1234/', '--user-data-dir=isolated profile'])
        self.assertIn('--start-maximized', args[0])
        self.assertEqual(startup.wShowWindow, 3)
        self.assertEqual(options['creationflags'], launcher.subprocess.CREATE_NO_WINDOW)

    def test_invalid_override_is_reported_without_falling_back(self):
        with patch.dict(launcher.os.environ, {'TERMGRID_BROWSER_PATH': 'not-a-browser'}):
            with self.assertRaisesRegex(RuntimeError, 'TERMGRID_BROWSER_PATH'):
                launcher.chrome_path()

    def test_browser_path_can_be_discovered_from_registry(self):
        key = MagicMock()
        with (
            patch.dict(launcher.os.environ, {}, clear=True),
            patch.object(launcher.winreg, 'OpenKey', return_value=key),
            patch.object(launcher.winreg, 'QueryValueEx', return_value=('found-browser.exe', 1)),
            patch.object(launcher.Path, 'is_file', return_value=True),
        ):
            self.assertEqual(launcher.chrome_path(), 'found-browser.exe')
