"""Verify the shared defaults and layout-specific catalog in source and portable copies."""

import json
import os
import shutil
import subprocess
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
        self.defaults = self.root / 'config' / 'default.template.jsonc'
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
                layout = load_layout(fixture / 'config' / 'default.jsonc', root=fixture)
                recipes = {item['id']: item for item in layout.catalog.metadata}
                self.assertEqual([], layout.panes)
                self.assertEqual(['powershell', 'cmd', 'other'], list(recipes))
                self.assertTrue(recipes['other']['other'])
                self.assertTrue(recipes['other']['configurable'])
                self.assertEqual(fixture / 'config' / 'default.template.jsonc', layout.catalog.path)

    def test_external_catalog_does_not_override_shared_defaults(self):
        external = self.root / 'external' / self.defaults.name
        external.parent.mkdir()
        shutil.copyfile(self.defaults, external)
        for selector in (f'../external/{external.name}', str(external)):
            layout = self.layout('layouts/personal.jsonc', template_file=selector)
            with self.subTest(selector=selector):
                external.write_text('{"min_port": 3333, "settings": {"fontSize": 27}, "pane_templates": {}}')
                self.assertEqual(load_layout(layout, root=self.root).settings["fontSize"], 17)

    @unittest.skipUnless(os.name == 'nt', 'Windows directory junction')
    def test_junction_alias_does_not_select_the_builtin_catalog(self):
        alias = self.root / 'redirected'
        result = subprocess.run(
            ['cmd.exe', '/d', '/c', 'mklink', '/J', str(alias), str(self.defaults.parent)],
            capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=10,
        )
        self.assertEqual(0, result.returncode, result.stderr)
        self.addCleanup(alias.rmdir)
        layout = self.layout(template_file=f'./{alias.name}/{self.defaults.name}')
        with self.assertRaisesRegex(ValueError, 'redirected path to the built-in template catalog'):
            load_layout(layout, root=self.root)

    def test_portable_catalog_inheritance_preserves_shell_and_agent_recipes(self):
        app = self.root / 'portable'
        write_portable_helpers(app)
        personal = app / 'config' / 'layouts' / 'private.jsonc'
        catalog = app / 'config' / 'private-templates.jsonc'
        for path in (personal, catalog, app / 'config/layouts/derek.jsonc',
                     app / 'config/agentchattr.config.jsonc', app / 'config/agentchattr.jsonc'):
            self.assertFalse(path.exists())

        wrapper = self.root / 'fixture-agent'
        wrapper.mkdir()
        (wrapper / 'wrapper.py').touch()
        client = wrapper / 'aichat/wrappers/managed.py'
        client.parent.mkdir(parents=True)
        client.touch()
        self.layout(
            personal.relative_to(self.root), template_file='../private-templates.jsonc',
        )
        shell_names = {'cmd', 'powershell', 'other'}
        agent_names = {'fixture-agent'}
        catalog.write_text(json.dumps({
            'extends': {'pane_templates': ['powershell', 'cmd', 'other']},
            'variables': {'FIXTURE_AGENT': str(wrapper)},
            'template_types': {
                'wrapper': {'executable': sys.executable, 'cwd': '${FIXTURE_AGENT}', 'ptyBridge': True},
            },
            'pane_templates': {
                'fixture-agent': {
                    'template_type': 'wrapper', 'label': 'Fixture Agent', 'icon': 'codex',
                    'badge': {'colors': ['#10a37f'], 'iconFile': 'assets/badges/codex.svg'},
                    'args': ['${FIXTURE_AGENT}/wrapper.py', 'codex', '--name', '${name}'],
                },
            },
        }), encoding='utf-8')

        comspec = str(Path(sys.executable).resolve())
        powershell = self.root / 'bin' / 'pwsh.exe'
        powershell.parent.mkdir()
        powershell.touch()
        powershell.chmod(0o755)
        environ = {'COMSPEC': comspec, 'PATH': str(powershell.parent)}
        default = load_layout(app / 'config' / 'default.jsonc', root=app, environ=environ)
        agent = load_layout(personal, root=app, environ=environ)
        self.assertEqual(catalog, agent.catalog.path)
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

        pane = agent.catalog.resolve('fixture-agent', 'Unit One')
        self.assertEqual(Path(sys.executable).resolve(), Path(pane['command'][0]).resolve())
        self.assertEqual(wrapper / 'wrapper.py', Path(pane['command'][1]).resolve())
        self.assertEqual(['codex', '--name', 'Unit One'], pane['command'][2:])
        self.assertEqual(str(wrapper), pane['cwd'])
        self.assertTrue(pane['autoStart'])
        self.assertTrue(pane['ptyBridge'])
        self.assertEqual(pane['managedAgent'], 'codex')
        self.assertEqual(pane['mode'], 'stream')
        for level in ("minimal", "concise", "verbose"):
            resolved = agent.catalog.resolve("fixture-agent", "Unit One", overrides={"verbosity": level})
            self.assertEqual(resolved["verbosity"], level)
        with self.assertRaisesRegex(LayoutConfigError, "verbosity must be"):
            agent.catalog.resolve("fixture-agent", "Unit One", overrides={"verbosity": "invalid"})
        client.unlink()
        with self.assertRaisesRegex(LayoutConfigError, 'Update aiChat'):
            agent.catalog.resolve('fixture-agent', 'Unit One')
        client.touch()
        self.assertEqual('Fixture Agent', metadata['fixture-agent']['label'])
        self.assertEqual('codex', metadata['fixture-agent']['icon'])
        self.assertEqual(
            {'colors': ['#10a37f'], 'iconFile': 'assets/badges/codex.svg'}, metadata['fixture-agent']['badge'],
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
        self.assertEqual(self.root / 'logs' / 'runtime' / 'fixture', selected.data_dir)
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
    def test_unused_templates_setting_cannot_select_a_catalog(self):
        layout = self.layout(templates="old.jsonc")
        self.assertEqual(load_layout(layout, root=self.root).catalog.path, self.defaults)

    def test_port_range_includes_both_endpoints_and_names_invalid_defaults(self):
        self.write_defaults(min_port=18799, max_port=18799)
        defaults = load_defaults(self.root)
        self.assertEqual((18799, 18799), (defaults['min_port'], defaults['max_port']))
        for changes in ({'min_port': True}, {'min_port': 1023}, {'max_port': 65536},
                        {'min_port': 8801}, {'max_port': None}, {'min_port': 8791.0}):
            with self.subTest(changes=changes):
                self.write_defaults(**changes)
                with self.assertRaisesRegex(ValueError, r'default\.template\.jsonc:\d+:\d+:'):
                    load_defaults(self.root)
