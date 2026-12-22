import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import service
from backend.api.settings_routes import bootstrap
from backend.pane_autostart import start_automatic
from backend.app_factory import lifespan
from backend.panes import Pane
from tests._test_paths import TEMP
from tests.layout_fixture import write_pane_layout


class DefaultConfigTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_directory_after_preflight_fails_only_its_pane(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            missing = str(Path(tmp) / 'removed')
            pane = Pane({'id': 'missing', 'title': 'Missing', 'role': 'custom', 'cwd': missing,
                         'command': [sys.executable], 'autoStart': True}, asyncio.get_running_loop())
            healthy = Pane(pane.definition | {'id': 'healthy', 'cwd': tmp}, asyncio.get_running_loop())
            with patch.object(healthy, 'start') as start:
                await start_automatic([pane, healthy])
            self.assertEqual(pane.status, 'failed')
            self.assertIn(missing, pane.start_error)
            start.assert_called_once_with(input_gate_held=True)

    async def test_generic_config_initializes_blank_workspace_without_sidecars(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            directory = Path(tmp)
            layout = write_pane_layout(directory)
            app = service.create_app()
            with patch.dict('os.environ', {'TERMGRID_INSTANCE_CONFIG': str(layout)}):
                async with lifespan(app):
                    boot = await bootstrap(app.state.termgrid)
                    self.assertEqual(boot['panes'], [])
                    self.assertEqual([(space['name'], space['layout']) for space in boot['settings']['workspaces']],
                                     [('Workspace', {})])
            self.assertFalse((directory / 'panes.json').exists())
            self.assertFalse((directory / 'settings.json').exists())
