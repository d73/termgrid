import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import config_defaults, paths
from backend.layout_config import load_layout
from tests._test_paths import ROOT, TEMP


class ConfigDefaultsTests(unittest.TestCase):
    def test_shipped_settings_preserve_previous_defaults(self):
        self.assertEqual({
            'theme': 'system', 'fontSize': 14, 'fontFamily': 'Consolas', 'terminalPalette': 'dark-slate',
            'cursorStyle': 'block', 'cursorBlink': True, 'multilinePasteGuard': False, 'rightClick': 'menu',
            'attentionAlert': 'mute', 'scrollback': 5000, 'confirmExit': True, 'copyOnSelection': False,
        }, config_defaults.load_defaults(ROOT)['settings'])
        default = load_layout(ROOT / 'default.jsonc', root=ROOT)
        self.assertIs(default.settings['saveLayoutOnEdit'], True)

    def test_shipped_config_profiles_have_distinct_data_paths(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            folder = Path(directory)
            root = folder / 'termgrid'
            shutil.copytree(ROOT / 'config', root / 'config')
            for name in ('default.jsonc', 'derek.jsonc'):
                shutil.copy2(ROOT / name, root / name)

            default = load_layout(root / 'default.jsonc', root=root)
            self.assertEqual([], default.panes)
            self.assertIsNone(default.port)
            self.assertEqual(root / 'data' / 'default', default.data_dir)

            integration = folder / 'agentchattr'
            python = integration / '.venv' / 'Scripts' / 'python.exe'
            python.parent.mkdir(parents=True)
            python.touch()
            for name in ('wrapper.py', 'wrapper_pty.py', 'pty_bridge.py', 'pty_activity.py'):
                (integration / name).touch()
            derek = load_layout(root / 'derek.jsonc', root=root)
            self.assertEqual(root / 'data' / derek.profile, derek.data_dir)
            self.assertNotEqual(default.data_dir, derek.data_dir)
            worker = next(pane for pane in derek.panes if pane['title'] == 'c1')
            prime = next(pane for pane in derek.panes if pane['title'] == 'Prime')
            self.assertEqual([prime['id']], worker['readyAfter'])
            self.assertIn('c1', worker['command'])
            self.assertEqual(str(python), worker['command'][0])
            (integration / 'pty_bridge.py').unlink()
            with self.assertRaisesRegex(ValueError, r'agentchattr\.jsonc:.*pty_bridge\.py'):
                load_layout(root / 'derek.jsonc', root=root)

    def test_missing_defaults_report_path(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            root = Path(directory)
            with self.assertRaises(ValueError) as error:
                config_defaults.load_defaults(root)
            self.assertIn(str(root / 'config' / 'default.jsonc'), str(error.exception))

    def test_malformed_defaults_identify_source_position(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            root = Path(directory)
            current = root / 'config' / 'default.jsonc'
            current.parent.mkdir()
            current.write_text('// Shared defaults\n{"min_port": }', encoding='utf-8-sig')
            with self.assertRaises(ValueError) as error:
                config_defaults.load_defaults(root)
            self.assertIn(f'{current}:2:', str(error.exception))

    def test_raw_default_and_explicit_profile_select_distinct_layouts(self):
        with (tempfile.TemporaryDirectory(dir=TEMP) as directory,
              patch.dict('os.environ', clear=True), patch.object(paths, 'app_root', return_value=Path(directory))):
            root = Path(directory)
            self.assertEqual('default', paths.configured_profile())
            self.assertEqual(root / 'default.jsonc', paths.configured_layout_path())
            (root / 'custom.json').write_text('{}', encoding='utf-8')
            with patch.dict('os.environ', {'TERMGRID_PROFILE': 'custom'}):
                self.assertEqual(root / 'custom.jsonc', paths.configured_layout_path())
