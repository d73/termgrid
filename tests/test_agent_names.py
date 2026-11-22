import json
import tempfile
import unittest
from pathlib import Path

from termgrid.agent_names import remove_launch_prefixes


class AgentLaunchNamesTests(unittest.TestCase):
    def test_existing_names_and_matching_labels_are_updated(self):
        panes = [
            {'id': 'claude', 'role': 'claude', 'title': 'Claude', 'command': ['wrapper', '--name', 't-claude']},
            {'id': 'worker', 'role': 'codex', 'title': 't-c3', 'command': ['wrapper', '--label', 't-c3', '--name', 't-c3']},
            {'id': 'shell', 'role': 'shell', 'title': 'shell', 'command': ['cmd', '--name', 't-unchanged']},
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'panes.json'
            path.write_text(json.dumps(panes))
            remove_launch_prefixes(path)
            actual = json.loads(path.read_text())
            self.assertEqual(actual[0]['command'][-1], 'claude')
            self.assertEqual(actual[1]['command'], ['wrapper', '--label', 'c3', '--name', 'c3'])
            self.assertEqual(actual[1]['title'], 'c3')
            self.assertEqual(actual[2], panes[2])
            self.assertEqual([p['id'] for p in actual], ['claude', 'worker', 'shell'])
            saved = path.read_bytes()
            remove_launch_prefixes(path)
            self.assertEqual(path.read_bytes(), saved)

    def test_collision_is_rejected_before_any_write(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'panes.json'
            path.write_text(json.dumps([{'role': 'codex', 'command': ['wrapper', '--name', name]} for name in ('t-c1', 'c1')]))
            before = path.read_bytes()
            with self.assertRaises(ValueError):
                remove_launch_prefixes(path)
            self.assertEqual(path.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
