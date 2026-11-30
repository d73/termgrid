import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import control, control_entry
from tests._test_paths import TEMP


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

    def test_old_generic_path_resolves_only_when_explicit_file_is_absent(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            root = Path(directory)
            legacy = root / 'generic.json'
            current = root / 'default.jsonc'
            raw = {'profile': 'default', 'template_file': 'missing.jsonc',
                   'workspaces': [{'workspace': 'Console', 'panes': []}]}
            current.write_text(json.dumps(raw), encoding='utf-8')
            with (patch.object(control, 'app_root', return_value=root), patch.object(control, 'stop') as stop):
                self.assertEqual(0, control.main(['stop', '--config', str(legacy)]))
                self.assertEqual(current, stop.call_args.args[0].layout)
                legacy.write_text(json.dumps(raw | {'profile': 'generic'}), encoding='utf-8')
                self.assertEqual(0, control.main(['stop', '--config', str(legacy)]))
                self.assertEqual(legacy, stop.call_args.args[0].layout)
