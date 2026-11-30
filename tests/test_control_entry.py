import sys
import unittest
from unittest.mock import patch

from backend import control, control_entry


class ControlEntryTests(unittest.TestCase):
    def test_legacy_wrapper_forwards_action_layout_and_force(self):
        with (patch.object(sys, 'argv', ['control_entry', 'user.json', 'stop', '--force']),
              patch.object(control, 'main', return_value=0) as main):
            self.assertEqual(0, control_entry.main())
        main.assert_called_once_with(['stop', '--force', '--config', 'user.json'])

    def test_invalid_config_does_not_call_control_action(self):
        with (patch.object(sys, 'argv', ['control_entry', 'missing-config.json', 'stop']),
              patch.object(control, 'stop') as stop):
            self.assertEqual(1, control_entry.main())
        stop.assert_not_called()
