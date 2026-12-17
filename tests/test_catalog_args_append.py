"""Verify argsAppend inheritance, the stock AI wrapper types, and every local profile catalog."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.layout_config import LayoutConfigError
from backend.pane_catalog import Catalog, aichat_wrapper, wrapper_root
from tests._test_paths import ROOT, TEMP

ENVIRON = {'COMSPEC': 'cmd.exe', 'USERPROFILE': 'C:/u', 'LOCALAPPDATA': 'C:/l'}


class ArgsAppendTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(TemporaryDirectory(dir=TEMP)))

    def load(self, document):
        path = self.dir / 'catalog.jsonc'
        path.write_text(json.dumps(document), encoding='utf-8')
        return Catalog.load(path, ROOT, ENVIRON)

    def args(self, catalog, name):
        return [item.text() for item in catalog.resolved_recipe(
            catalog._recipes[name], 'Ada', job_title='Builder')['args'].elements()]

    def test_append_extends_each_level_of_the_chain(self):
        catalog = self.load({'template_types': {
            'base': {'executable': 'tool.exe', 'args': ['a']},
            'mid': {'template_type': 'base', 'argsAppend': ['b', '${name}']},
        }, 'pane_templates': {'leaf': {'template_type': 'mid', 'argsAppend': ['c']}}})
        self.assertEqual(['a', 'b', 'Ada', 'c'], self.args(catalog, 'leaf'))

    def test_append_requires_inherited_args_and_forbids_args(self):
        with self.assertRaisesRegex(LayoutConfigError, 'requires an args array inherited'):
            self.load({'pane_templates': {'x': {'executable': 'tool.exe', 'argsAppend': ['a']}}})
        with self.assertRaisesRegex(LayoutConfigError, 'cannot be combined with args'):
            self.load({'template_types': {'base': {'executable': 'tool.exe', 'args': ['a']}},
                       'pane_templates': {'x': {'template_type': 'base', 'args': ['b'], 'argsAppend': ['c']}}})

    def test_wrapper_compatibility_requires_aichat_and_respects_explicit_path(self):
        old = self.dir / "wrapper.py"
        new = self.dir / "scripts" / "wrapper.py"
        new.parent.mkdir()
        new.touch()
        self.assertEqual(aichat_wrapper(old), old)
        managed = self.dir / "aichat/wrappers/managed.py"
        managed.parent.mkdir(parents=True)
        managed.touch()
        self.assertEqual(aichat_wrapper(old), new)
        old.touch()
        self.assertEqual(aichat_wrapper(old), old)
        new.unlink()
        self.assertEqual(aichat_wrapper(new), old)

    def test_nested_install_named_scripts_wins_over_outer_wrapper(self):
        inner = self.dir / "scripts"
        for root in (self.dir, inner):
            client = root / "aichat/wrappers/managed.py"
            client.parent.mkdir(parents=True)
            client.touch()
        (self.dir / "wrapper.py").touch()
        target = inner / "scripts/wrapper.py"
        target.parent.mkdir()
        target.touch()
        self.assertEqual(aichat_wrapper(inner / "wrapper.py"), target)
        self.assertEqual(wrapper_root(target), inner)

    def test_mixed_case_scripts_uses_the_installation_client(self):
        managed = self.dir / "aichat/wrappers/managed.py"
        managed.parent.mkdir(parents=True)
        managed.touch()
        old = self.dir / "wrapper.py"
        old.touch()
        new = self.dir / "Scripts/wrapper.py"
        self.assertEqual(aichat_wrapper(new), old)
        new.parent.mkdir()
        new.touch()
        self.assertEqual(aichat_wrapper(new), new)
        self.assertEqual(wrapper_root(new), self.dir)

    def test_append_must_be_an_array(self):
        with self.assertRaisesRegex(LayoutConfigError, 'expected an array'):
            self.load({'template_types': {'base': {'executable': 'tool.exe', 'args': ['a']}},
                       'pane_templates': {'x': {'template_type': 'base', 'argsAppend': 'b'}}})

    def test_stock_wrapper_types_compose_the_wrapper_command_line(self):
        catalog = self.load({
            'extends': {'template_types': ['claude_wrapper', 'codex_leader', 'codex_worker']},
            'pane_templates': {
                'claude': {'template_type': 'claude_wrapper', 'argsAppend': ['--', '--model', 'm']},
                'leader': {'template_type': 'codex_leader', 'argsAppend': ['--model', 'g']},
                'worker': {'template_type': 'codex_worker'},
            },
        })
        wrapper = '/aiChat/scripts/wrapper.py'
        claude = self.args(catalog, 'claude')
        self.assertTrue(claude[0].replace('\\', '/').endswith(wrapper))
        self.assertEqual(['claude', '--name', 'Ada', '--role', 'Builder', '--inherit-cwd', '--', '--model', 'm'],
                         claude[1:])
        scratch = str(ROOT.parent / 'Temp' / 'Scratch' / 'Ada')
        self.assertEqual(['codex', '--name', 'Ada', '--role', 'Builder', '--inherit-cwd', '--', '--no-daemon',
                          '--approve-for-me', '--add-dir', scratch, '--model', 'g'], self.args(catalog, 'leader')[1:])
        self.assertEqual(['--inherit-cwd', '--color', 'hex:F0F8FF', '--', '--no-daemon', '--approve-for-me',
                          '--add-dir', scratch], self.args(catalog, 'worker')[6:])

    def test_extends_override_form_accepts_args_append(self):
        catalog = self.load({'extends': {'template_types': {'codex_leader': {}}, 'pane_templates': {}},
                             'pane_templates': {'x': {'template_type': 'codex_leader', 'argsAppend': ['--model', 'g']}}})
        self.assertEqual(['--model', 'g'], self.args(catalog, 'x')[-2:])

    def test_scratch_is_a_reserved_per_pane_variable(self):
        catalog = self.load({'template_types': {'base': {'executable': 'tool.exe'}},
                             'pane_templates': {'x': {'template_type': 'base', 'args': ['${scratch}']}}})
        self.assertEqual([str(ROOT.parent / 'Temp' / 'Scratch' / 'Ada')], self.args(catalog, 'x'))
        self.assertTrue(next(item for item in catalog.metadata if item['id'] == 'x')['usesPaneName'])
        with self.assertRaisesRegex(LayoutConfigError, 'reserved variable name'):
            self.load({'variables': {'scratch': 'x'}, 'pane_templates': {'x': {'executable': 'tool.exe'}}})
        with self.assertRaisesRegex(LayoutConfigError, 'only available in a pane recipe'):
            self.load({'variables': {'v': '${scratch}'}, 'pane_templates': {'x': {'executable': 'tool.exe', 'args': ['${v}']}}})

    def test_local_profile_catalogs_load(self):
        # Profile catalogs are git-ignored personal files, so check whichever exist on this machine.
        paths = sorted((ROOT / 'config').glob('*/config.jsonc'))
        if not paths:
            self.skipTest('no local profile catalogs')
        environ = ENVIRON | {'MODEL': 'm', 'EFFORT': 'e'}
        for path in paths:
            with self.subTest(profile=path.parent.name):
                catalog = Catalog.load(path, ROOT, environ)
                for recipe in catalog._recipes.values():
                    catalog.resolved_recipe(recipe, 'Ada', job_title='Builder')


if __name__ == '__main__':
    unittest.main()
