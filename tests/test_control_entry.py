import unittest
from unittest.mock import patch

from backend import control


class ControlEntryTests(unittest.TestCase):
    def test_invalid_config_does_not_call_control_action(self):
        with patch.object(control, 'stop') as stop:
            self.assertEqual(1, control.main(['stop', '--config', 'missing-config.json']))
        stop.assert_not_called()
