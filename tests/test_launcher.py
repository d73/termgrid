import unittest
from unittest.mock import MagicMock, patch

from termgrid import launcher


class LauncherTests(unittest.TestCase):
    def test_default_browser_opens_local_url_without_activation_hint(self):
        shell = MagicMock(return_value=33)
        with patch.object(launcher.ctypes, "windll", create=True) as windll:
            windll.shell32.ShellExecuteW = shell
            launcher.open_default_browser("http://127.0.0.1:8791/")
        shell.assert_called_once_with(None, "open", "http://127.0.0.1:8791/", None, None, 7)

    def test_default_browser_failure_is_reported(self):
        with patch.object(launcher.ctypes, "windll", create=True) as windll:
            windll.shell32.ShellExecuteW.return_value = 31
            with self.assertRaisesRegex(OSError, "ShellExecute error 31"):
                launcher.open_default_browser("http://127.0.0.1:8791/")
