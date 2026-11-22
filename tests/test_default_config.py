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
