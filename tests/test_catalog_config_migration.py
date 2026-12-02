"""Verify the shared defaults and layout-specific catalog in source and portable copies."""

import json
import shutil
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.config_defaults import load_defaults
from backend.layout_config import LayoutConfigError, load_layout, load_layout_identity
from scripts.portable.build_portable import write_portable_helpers
from tests._test_paths import ROOT, TEMP


class CatalogConfigMigrationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(dir=TEMP)))
        self.defaults = self.root / 'config' / 'default.jsonc'
        self.defaults.parent.mkdir()
        self.write_defaults()

    def write_defaults(self, **changes):
        defaults = {'min_port': 8791, 'max_port': 8800, 'settings': {'fontSize': 17, 'theme': 'system'},
                    'pane_templates': {}}
        self.defaults.write_text('// Shared defaults\n' + json.dumps(defaults | changes, indent=2), encoding='utf-8-sig')

    def layout(self, name='profile.jsonc', **fields):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = {'profile': 'fixture', 'workspaces': [{'workspace': 'Fixture', 'panes': []}]}
        path.write_text(json.dumps(raw | fields, indent=2), encoding='utf-8')
        return path

    def catalog(self, name, executable, cwd):
        catalog = self.root / name
        catalog.parent.mkdir(parents=True, exist_ok=True)
        catalog.write_text(json.dumps({'pane_templates': {'fixture-shell': {'executable': executable, 'cwd': cwd}}}),
                           encoding='utf-8')
        return catalog

    def test_implicit_default_layout_has_built_in_shells_without_creating_a_pane(self):
        for fixture in (ROOT, self.root / 'portable'):
            with self.subTest(fixture=fixture):
                if fixture != ROOT:
                    fixture.mkdir()
                    write_portable_helpers(fixture)
                layout = load_layout(fixture / 'config' / 'layouts' / 'default.jsonc', root=fixture)
                recipes = {item['id']: item for item in layout.catalog.metadata}
                self.assertEqual([], layout.panes)
                self.assertEqual(['powershell', 'cmd', 'other'], list(recipes))
                self.assertTrue(recipes['other']['other'])
                self.assertTrue(recipes['other']['configurable'])
                self.assertEqual(fixture / 'config' / 'default.jsonc', layout.catalog.path)

    def test_portable_catalog_inheritance_preserves_shell_and_agent_recipes(self):
        app = self.root / 'portable'
        write_portable_helpers(app)
        agentchattr = self.root / 'agentchattr'
        wrapper_python = agentchattr / '.venv' / 'Scripts' / 'python.exe'
        wrapper_python.parent.mkdir(parents=True)
        wrapper_python.touch()
        for script in ('wrapper.py', 'wrapper_pty.py', 'pty_bridge.py', 'pty_activity.py'):
            (agentchattr / script).touch()

        comspec = str(Path(sys.executable).resolve())
        powershell = self.root / 'bin' / 'pwsh.exe'
        powershell.parent.mkdir()
        powershell.touch()
        powershell.chmod(0o755)
        environ = {'COMSPEC': comspec, 'USERPROFILE': str(self.root),
                   'LOCALAPPDATA': str(self.root), 'PATH': str(powershell.parent)}
        default = load_layout(app / 'config' / 'layouts' / 'default.jsonc', root=app, environ=environ)
        derek_path = app / 'config' / 'layouts' / 'derek.jsonc'
        agent = load_layout(derek_path, root=app, environ=environ)
        self.assertEqual(app / 'config' / 'agentchattr.jsonc', agent.catalog.path)
        shell_names = {'cmd', 'powershell', 'other'}
        agent_names = {'claude', 'antigravity', 'codex-leader', 'codex-worker'}
        self.assertEqual(shell_names, default.catalog.templates.keys())
        self.assertEqual(shell_names | agent_names, agent.catalog.templates.keys())

        metadata = {item['id']: item for item in agent.catalog.metadata}
        self.assertEqual(shell_names | agent_names, metadata.keys())
        self.assertEqual(['powershell', 'cmd', 'other'], [name for name in metadata if name in shell_names])

        for name in shell_names:
            with self.subTest(shell=name):
                self.assertEqual(default.catalog.resolve(name, name), agent.catalog.resolve(name, name))

        cmd = default.catalog.resolve('cmd', 'Command Prompt')
        other = default.catalog.resolve('other', 'Other')
        self.assertEqual([comspec, '/d', '/s', '/q', '/k'], cmd['command'])
        self.assertEqual(cmd['command'], other['command'])
        self.assertEqual([str(powershell), '-NoExit'], default.catalog.resolve('powershell', 'PowerShell')['command'])
        for pane in (cmd, other):
            self.assertEqual(('shell', 'cmd', True), (pane['kind'], pane['shellType'], pane['configurable']))
        self.assertTrue(cmd['autoStart'])
        self.assertTrue(other['other'])
        self.assertFalse(other['autoStart'])

        powershell.rename(powershell.with_name('powershell.exe'))
        self.assertEqual(str(powershell.with_name('powershell.exe')),
                         default.catalog.resolve('powershell', 'PowerShell')['command'][0])
        powershell.with_name('powershell.exe').unlink()
        with self.assertRaisesRegex(LayoutConfigError, 'executable not found'):
            default.catalog.resolve('powershell', 'PowerShell')
        self.assertEqual(cmd, default.catalog.resolve('cmd', 'Command Prompt'))

        for recipe, icon, label in (
            ('claude', 'claude', 'Claude'),
            ('antigravity', 'antigravity', 'Agy'),
            ('codex-leader', 'codex', 'Prime'),
            ('codex-worker', 'codex', 'codex-worker'),
        ):
            with self.subTest(recipe=recipe):
                pane = agent.catalog.resolve(recipe, 'Unit One')
                self.assertEqual(wrapper_python, Path(pane['command'][0]))
                self.assertEqual(agentchattr / 'wrapper.py', Path(pane['command'][1]).resolve())
                self.assertEqual(['--name', 'Unit One'], pane['command'][3:5])
                self.assertEqual(str(agentchattr), pane['cwd'])
                self.assertTrue(pane['autoStart'])
                self.assertTrue(pane['ptyBridge'])
                self.assertEqual(label, metadata[recipe]['label'])
                self.assertEqual(icon, metadata[recipe]['icon'])

        for recipe in ('codex-leader', 'codex-worker'):
            with self.subTest(badge=recipe):
                self.assertEqual(
                    {'colors': ['#10a37f'], 'iconFile': 'assets/badges/codex.svg'},
                    metadata[recipe]['badge'],
                )

    def test_selected_catalog_replaces_built_ins_and_keeps_catalog_relative_paths(self):
        source = self.root / 'catalogs'
        (source / 'bin').mkdir(parents=True)
        (source / 'work').mkdir()
        exe = source / 'bin' / 'child.exe'
        exe.touch()
        self.write_defaults(pane_templates={'built-in': {'executable': str(exe), 'cwd': str(source)}})
        catalog = self.catalog('catalogs/custom.jsonc', './bin/child.exe', './work')
        spaces = [{'workspace': 'Fixture', 'panes': ['fixture-shell']}]
        layout = self.layout('profiles/custom.jsonc', workspaces=spaces, settings={'theme': 'dark'},
                             template_file='../catalogs/custom.jsonc')
        selected = load_layout(layout, root=self.root)
        self.assertEqual(catalog, selected.catalog.path)
        self.assertEqual({'fixture-shell'}, {item['id'] for item in selected.catalog.metadata})
        self.assertEqual([str(exe)], selected.panes[0]['command'])
        self.assertEqual(str(source / 'work'), selected.panes[0]['cwd'])
        self.assertEqual({'fontSize': 17, 'theme': 'dark'},
                         {name: selected.settings[name] for name in ('fontSize', 'theme')})
        self.assertEqual(self.root / 'data' / 'fixture', selected.data_dir)
        self.assertIsNone(selected.port)

    def test_app_anchored_recipe_resolves_identically_after_catalog_moves(self):
        (self.root / 'bin').mkdir()
        (self.root / 'work').mkdir()
        (self.root / 'bin' / 'child.exe').touch()
        original = self.catalog('catalog.jsonc', '${APP}/bin/child.exe', '${APP}/work')
        moved = self.root / 'config' / 'relocated.jsonc'
        shutil.copy2(original, moved)
        spaces = [{'workspace': 'Fixture', 'panes': ['fixture-shell']}]
        with_original = load_layout(self.layout(template_file='catalog.jsonc', workspaces=spaces), root=self.root)
        with_moved = load_layout(self.layout(template_file='./config/relocated.jsonc', workspaces=spaces), root=self.root)
        self.assertEqual(with_original.panes[0]['command'], with_moved.panes[0]['command'])
        self.assertEqual(with_original.panes[0]['cwd'], with_moved.panes[0]['cwd'])

    def test_catalog_errors_leave_control_identity_available(self):
        bad_path = self.layout(template_file='./config/missing.jsonc')
        self.assertEqual((bad_path, 'fixture'), load_layout_identity(bad_path))
        with self.assertRaises(LayoutConfigError) as missing:
            load_layout(bad_path, root=self.root)
        self.assertEqual(bad_path, missing.exception.path)
        self.assertGreater(missing.exception.line, 1)
        self.assertIn('template_file', str(missing.exception))
        self.assertIn(str(self.root / 'config' / 'missing.jsonc'), str(missing.exception))

        with self.assertRaisesRegex(LayoutConfigError, 'template_file') as recipe:
            load_layout(self.layout(workspaces=[{'workspace': 'Fixture', 'panes': ['missing-recipe']}]), root=self.root)
        self.assertEqual(bad_path, recipe.exception.path)
        self.assertIn('missing-recipe', str(recipe.exception))
    def test_legacy_templates_selector_is_unknown(self):
        for fields in ({'templates': 'old.jsonc'}, {'template_file': 'new.jsonc', 'templates': 'old.jsonc'}):
            with self.subTest(fields=fields):
                layout = self.layout(**fields)
                with self.assertRaisesRegex(LayoutConfigError, r":\d+:\d+: unknown field 'templates'") as raised:
                    load_layout(layout, root=self.root)
                self.assertEqual(layout, raised.exception.path)

    def test_port_range_includes_both_endpoints_and_names_invalid_defaults(self):
        self.write_defaults(min_port=18799, max_port=18799)
        defaults = load_defaults(self.root)
        self.assertEqual((18799, 18799), (defaults['min_port'], defaults['max_port']))
        for changes in ({'min_port': True}, {'min_port': 1023}, {'max_port': 65536},
                        {'min_port': 8801}, {'max_port': None}, {'min_port': 8791.0}):
            with self.subTest(changes=changes):
                self.write_defaults(**changes)
                with self.assertRaisesRegex(ValueError, r'default\.jsonc:\d+:\d+:'):
                    load_defaults(self.root)
