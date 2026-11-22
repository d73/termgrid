"""Default configuration and migration preserve existing user state."""
import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from backend import service
from backend.instance_config import apply_instance_config
from backend.launch_entry import apply_config
from backend.legacy_migration import migrate
from tests._test_paths import TEMP

ROOT = Path(__file__).resolve().parent.parent


class DefaultConfigTests(unittest.TestCase):
    def test_default_config_selects_generic_and_initial_workspace(self):
        env = {}
        apply_config(ROOT / 'default.json', env)
        self.assertEqual(env['TERMGRID_PROFILE'], 'generic')
        self.assertEqual(env['TERMGRID_PORT'], '8792')
        self.assertEqual(Path(env['TERMGRID_DATA_DIR']), ROOT / 'data' / 'generic')
        self.assertEqual(Path(env['TERMGRID_INSTANCE_CONFIG']), ROOT / 'default.json')
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            data = Path(tmp)
            async def run():
                with (patch.object(service, 'DATA', data), patch.dict(os.environ, env),
                      patch.object(service, 'start_automatic', new_callable=AsyncMock)):
                    async with service.lifespan(service.app):
                        self.assertEqual(service.PANES, {})
            asyncio.run(run())
            self.assertEqual(json.loads((data / 'panes.json').read_text()), [])
            settings = json.loads((data / 'settings.json').read_text())
            self.assertEqual([(w['name'], w['layout']) for w in settings['workspaces']], [('Workspace', {})])
            settings['workspaces'][0]['name'] = 'My saved tab'
            (data / 'settings.json').write_text(json.dumps(settings))
            asyncio.run(run())
            self.assertEqual(json.loads((data / 'settings.json').read_text())['workspaces'][0]['name'], 'My saved tab')

    def test_generic_removes_only_the_old_launcher(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            data = Path(tmp)
            panes = [{'id': 'launcher', 'role': 'launcher'}, {'id': 'mine', 'role': 'shell'}]
            (data / 'panes.json').write_text(json.dumps(panes))
            settings = {'version': 1, 'workspaces': [{'name': 'Kept', 'layout': {'mine': {}}}]}
            (data / 'settings.json').write_text(json.dumps(settings))
            migrate(data, 'generic')
            migrate(data, 'generic')
            self.assertEqual(json.loads((data / 'panes.json').read_text()), panes[1:])
            self.assertEqual(json.loads((data / 'settings.json').read_text()), settings)

    def test_legacy_ai_config_preserves_launcher_options_as_normal_pane(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            data = Path(tmp)
            config = json.loads((ROOT / 'ai-config.json').read_text())
            config.pop('consoles')
            config['workspaces'].pop(0)
            config['launcher'] = {'startSupportServices': False}
            path = data / 'config.json'
            path.write_text(json.dumps(config))
            unrelated = {'id': 'cmd', 'title': 'My cmd', 'role': 'custom', 'command': ['other'], 'cwd': tmp}
            (data / 'panes.json').write_text(json.dumps([unrelated]))
            with patch.dict(os.environ, {'TERMGRID_AGENTCHATTR_DIR': str(ROOT)}):
                apply_instance_config(path, data, ROOT)
                first_panes = json.loads((data / 'panes.json').read_text())
                first_settings = json.loads((data / 'settings.json').read_text())
                apply_instance_config(path, data, ROOT)
            self.assertFalse(any(p['id'] == 'launcher' for p in first_panes))
            self.assertIn(unrelated, first_panes)
            cmd = next(p for p in first_panes if p.get('configSource') == 'legacy-launcher')
            self.assertEqual(cmd['id'], 'cmd-2')
            self.assertEqual(cmd['role'], 'shell')
            self.assertFalse(cmd['startSupportServices'])
            self.assertIn('cmd-2', first_settings['workspaces'][0]['layout'])
            self.assertEqual(json.loads((data / 'panes.json').read_text()), first_panes)
            self.assertEqual(json.loads((data / 'settings.json').read_text()), first_settings)

    def test_legacy_ai_saved_pane_is_preserved_on_migration(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            data = Path(tmp)
            (data / 'panes.json').write_text(json.dumps([
                {'id': 'launcher', 'role': 'launcher', 'command': [os.environ['COMSPEC']], 'cwd': tmp},
                {'id': 'cmd', 'role': 'custom', 'command': ['other'], 'cwd': tmp},
            ]))
            (data / 'settings.json').write_text(json.dumps({'version': 1, 'workspaces': [{'id': 'keep', 'name': 'Keep', 'layout': {}}]}))
            migrate(data, 'ai')
            panes = json.loads((data / 'panes.json').read_text())
            self.assertEqual([p['id'] for p in panes], ['cmd-2', 'cmd'])
            self.assertEqual(panes[0]['role'], 'shell')
            settings = json.loads((data / 'settings.json').read_text())
            self.assertIn('cmd-2', settings['workspaces'][0]['layout'])
            self.assertEqual(settings['workspaces'][1]['id'], 'keep')


if __name__ == '__main__':
    unittest.main()
