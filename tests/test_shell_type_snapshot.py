import unittest

from backend.panes import Pane


class ShellTypeSnapshotTests(unittest.TestCase):
    def test_shell_type_follows_declared_recipe_capability(self):
        for role, configuration, expected in (
            ('shell', {'shellType': 'cmd'}, 'cmd'),
            ('shell', {'shellType': 'powershell'}, 'powershell'),
            ('custom', {}, None),
        ):
            with self.subTest(role=role, configuration=configuration):
                pane = Pane({'id': 'x', 'title': 'Terminal', 'role': role, 'template': 'configured',
                             'command': ['terminal.exe'], 'cwd': '.'} | configuration, None)
                self.assertEqual(pane.snapshot().get('shellType'), expected)
                self.assertEqual(pane.snapshot()['template'], 'configured')
