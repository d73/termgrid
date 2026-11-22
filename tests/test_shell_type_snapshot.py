import unittest
from termgrid.panes import Pane


class ShellTypeSnapshotTests(unittest.TestCase):
    def test_shell_type_follows_actual_executable_not_display_name(self):
        for role, command, expected in (
            ('launcher', r'C:\Windows\System32\cmd.exe', 'cmd'),
            ('shell', r'C:\Program Files\PowerShell\pwsh.exe', 'powershell'),
            ('custom', r'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe', 'powershell'),
            ('launcher', r'C:\Tools\other.exe', None),
            ('codex', r'C:\Windows\System32\cmd.exe', None),
        ):
            with self.subTest(role=role, command=command):
                pane = Pane({'id': 'x', 'title': 'Not the executable', 'role': role, 'command': [command]}, None)
                self.assertEqual(pane.snapshot().get('shellType'), expected)
