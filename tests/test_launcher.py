import unittest
from unittest.mock import MagicMock, patch

from termgrid import launcher


class LauncherTests(unittest.TestCase):
    def test_opens_app_with_separate_profile_and_nonactivating_hint(self):
        startup = MagicMock()
        with (
            patch.object(launcher, 'chrome_path', return_value='browser.exe'),
            patch.object(launcher.subprocess, 'STARTUPINFO', return_value=startup),
            patch.object(launcher.subprocess, 'Popen') as popen,
        ):
            launcher.open_app('http://127.0.0.1:1234/', 'isolated profile')
        args, options = popen.call_args
        self.assertEqual(args[0][:3], ['browser.exe', '--app=http://127.0.0.1:1234/', '--user-data-dir=isolated profile'])
        self.assertIn('--start-minimized', args[0])
        self.assertEqual(startup.wShowWindow, 7)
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
