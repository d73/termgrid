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
            'managedTurnAction': 'queue',
            'attentionAlert': 'mute', 'scrollback': 5000, 'confirmExit': True, 'copyOnSelection': False,
        }, config_defaults.load_defaults(ROOT)['settings'])
        default = load_layout(paths.shipped_default_layout(ROOT), root=ROOT)
        self.assertNotIn('saveLayoutOnEdit', default.settings)

    def test_shipped_config_profiles_have_distinct_data_paths(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            folder = Path(directory)
            root = folder / 'termgrid'
            shutil.copytree(ROOT / 'config', root / 'config')
            default = load_layout(paths.shipped_default_layout(root), root=root)
            self.assertEqual([], default.panes)
            self.assertIsNone(default.port)
            self.assertEqual(root / 'logs' / 'runtime' / 'default', default.data_dir)

            example = load_layout(root / 'config' / 'example.config.jsonc', root=root)
            self.assertEqual(root / 'logs' / 'runtime' / 'example', example.data_dir)
            self.assertNotEqual(default.data_dir, example.data_dir)
            self.assertEqual('cmd', example.panes[0]['shellType'])

    def test_missing_defaults_report_path(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            root = Path(directory)
            (root / 'config').mkdir()
            shutil.copyfile(ROOT / 'config' / 'default.jsonc', root / 'config' / 'default.jsonc')
            with self.assertRaises(ValueError) as error:
                config_defaults.load_defaults(root)
            self.assertIn(str(root / 'config' / 'default.template.jsonc'), str(error.exception))

    def test_malformed_defaults_identify_source_position(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            root = Path(directory)
            current = root / 'config' / 'default.template.jsonc'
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
            self.assertEqual(paths.shipped_default_layout(root), paths.configured_layout_path())
            (root / 'custom.json').write_text('{}', encoding='utf-8')
            with patch.dict('os.environ', {'TERMGRID_PROFILE': 'custom'}):
                self.assertEqual(paths.layouts_dir(root) / 'custom.jsonc', paths.configured_layout_path())
