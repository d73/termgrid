import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from backend import service
from backend.launch_entry import apply_config
from tests._test_paths import TEMP

ROOT = Path(__file__).resolve().parent.parent


class DefaultConfigTests(unittest.TestCase):
    def test_missing_directory_fails_only_the_affected_pane(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            data = Path(tmp)
            definition = {'id': 'shell', 'role': 'shell', 'title': 'Shell', 'command': ['cmd.exe'],
                          'cwd': str(data / 'missing'), 'autoStart': True}
            path = data / 'panes.json'
            path.write_text(json.dumps([definition]), encoding='utf-8')
            start_automatic = service.start_automatic

            async def verify():
                with (patch.object(service, 'DATA', data), patch.object(service, 'PANES', {}),
                      patch.dict(os.environ, {'TERMGRID_INSTANCE_CONFIG': ''}),
                      patch.object(service, 'start_automatic', new_callable=AsyncMock)):
                    async with service.lifespan(service.app):
                        pane = service.PANES['shell']
                        await start_automatic([pane])
                        self.assertEqual(pane.status, 'failed')
                        self.assertIn(definition['cwd'], pane.start_error)
                self.assertEqual(json.loads(path.read_text(encoding='utf-8')), [definition])

            asyncio.run(verify())

    def test_unsupported_settings_version_does_not_block_bootstrap(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            data = Path(tmp)
            path = data / 'settings.json'
            path.write_text('{"version":2}', encoding='utf-8')
            with patch.object(service, 'DATA', data):
                result = asyncio.run(service.bootstrap())
            self.assertEqual(result['settings']['version'], 1)
            self.assertIn('Unsupported settings version', result['notice'])
            self.assertEqual(path.read_text(encoding='utf-8'), '{"version":2}')

    def test_generic_config_initializes_blank_workspace(self):
        env = {}
        apply_config(ROOT / 'generic.json', env)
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
