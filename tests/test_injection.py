import unittest
from unittest.mock import Mock, patch
from termgrid.panes import Pane


class InjectionTests(unittest.TestCase):
    def test_stopping_during_paste_never_sends_enter(self):
        pane = Pane({'id': 'x', 'title': 'X', 'role': 'cmd'}, None)
        pane.process = Mock()
        pane.status = 'running'
        with patch('termgrid.panes.time.sleep', side_effect=lambda _: setattr(pane, 'status', 'stopped')):
            with self.assertRaises(RuntimeError):
                pane.inject('hello')
        self.assertEqual(pane.process.write.call_count, 1)
