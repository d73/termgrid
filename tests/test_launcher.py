import unittest
from pathlib import Path

from termgrid.launcher import edge_arguments


class LauncherTests(unittest.TestCase):
    def test_edge_uses_dedicated_profile_without_shell_quoting(self):
        result = edge_arguments(r"C:\Program Files\Edge\msedge.exe", 8791, Path(r"C:\test profile\edge"))
        self.assertEqual(result[0], r"C:\Program Files\Edge\msedge.exe")
        self.assertIn("--app=http://127.0.0.1:8791/", result)
        self.assertIn(r"--user-data-dir=C:\test profile\edge", result)
        self.assertIn("--disable-background-mode", result)
        self.assertIn("--start-minimized", result)
