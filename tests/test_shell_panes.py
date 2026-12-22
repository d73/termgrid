import asyncio
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

from backend import service
from backend.api.dependencies import layout_runtime
from backend.api.pane_routes import create_pane, update_pane
from backend.api.settings_routes import bootstrap, put_settings, workspace_folders
from backend.app_factory import lifespan
from backend.layout_config import load_layout
from backend.pane_start import start_pane
from backend.panes import Pane
from tests._test_paths import TEMP
from tests.layout_fixture import write_layout


def shell_recipes():
    cmd = shutil.which('cmd.exe') or os.environ['COMSPEC']
    powershell = shutil.which('pwsh.exe') or shutil.which('powershell.exe')
    return {
        'prompt': {'executable': cmd, 'args': ['/d', '/s', '/q', '/k'], 'role': 'shell',
                   'shellType': 'cmd', 'configurable': True, 'autoStart': False},
        'script': {'executable': powershell, 'args': ['-NoExit'], 'role': 'shell',
                   'shellType': 'powershell', 'configurable': True, 'autoStart': False},
    }


class ShellPaneTests(unittest.IsolatedAsyncioTestCase):
    async def test_provider_split_is_one_session_edit(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            directory = Path(tmp)
            recipes = {"powershell": shell_recipes()["script"]}
            layout = write_layout(directory, [{"workspace": "Home", "panes": []}], recipes=recipes)
            original = layout.read_bytes()
            app = service.create_app()
            state = app.state.termgrid
            state.selected_layout = service.LayoutRuntime(layout, service.INSTALL_ROOT, session_dir=directory)
            with patch(
                "backend.team_providers.AIProvider.executable", return_value="C:/O'Brien/codex.exe"
            ):
                async with lifespan(app):
                    boot = await bootstrap(state)
                    draft = {"workspaceId": "split", "workspaceName": "dtu + Codex",
                             "name": "Codex", "template": "powershell", "provider": "codex",
                             "revision": boot["revision"], "cwd": tmp, "sidePane": "chat:dtu"}
                    for invalid in ({"sidePane": "https://example.org"}, {"provider": "unknown"}):
                        with self.assertRaises(HTTPException):
                            await create_pane(state, draft | invalid)
                    created = await create_pane(state, draft)
                    self.assertEqual(created["settings"]["workspaces"][-1]["sidePane"], "chat:dtu")
                    self.assertEqual(created["pane"]["shellConfig"]["command"], "& 'C:/O''Brien/codex.exe'")
                    settings = created["settings"]
                    settings["workspaces"][-1]["sideWidth"] = 45
                    settings["workspaces"].append({"id": "solo", "name": "Solo", "layout": {},
                                                   "sidePane": "builder"})
                    saved = await put_settings(state, {"revision": created["revision"], "settings": settings})
                    self.assertEqual(saved["settings"]["workspaces"][-1]["sidePane"], "builder")
                    self.assertEqual(saved["settings"]["workspaces"][-2]["sideWidth"], 45)
                    reopened = service.LayoutRuntime(layout, service.INSTALL_ROOT, session_dir=directory)
                    self.assertEqual(reopened.settings(), saved["settings"])
                    self.assertEqual(reopened.config.panes[-1]["id"], created["pane"]["id"])
                    self.assertEqual(layout.read_bytes(), original)
                    self.assertEqual(workspace_folders({"path": tmp})["path"], tmp)


    async def test_shell_edits_use_catalog_and_keep_startup_text_separate(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            directory = Path(tmp)
            layout = write_layout(directory, [{'workspace': 'Shells', 'panes': []}], recipes=shell_recipes())
            before = (layout.read_bytes(), layout.stat().st_mtime_ns)
            app = service.create_app()
            state = app.state.termgrid
            with patch.dict(os.environ, {'TERMGRID_INSTANCE_CONFIG': str(layout)}):
                async with lifespan(app):
                    boot = await bootstrap(state)
                    definition = {
                        'workspaceId': boot['settings']['activeWorkspaceId'], 'template': 'prompt', 'name': 'Custom shell',
                        'revision': boot['revision'], 'cwd': tmp, 'command': 'echo one', 'autoStart': False,
                    }
                    with self.assertRaises(HTTPException) as rejected:
                        await create_pane(state, definition)
                    self.assertIn('cannot contain spaces', rejected.exception.detail)
                    created = await create_pane(state, definition | {'name': 'CustomShell'})
                    pane_id = created['pane']['id']
                    pane = state.panes[pane_id]
                    self.assertNotIn('echo one', pane.definition['command'])
                    self.assertEqual(pane.terminal_launch()[1]['TERMGRID_CMD_RAW'], 'echo one')
                    edited = await update_pane(state, pane_id, {'name': 'ScriptShell', 'template': 'script',
                                                                 'command': 'Write-Output ${literal}',
                                                                 'revision': created['revision']})
                    self.assertEqual(edited['pane']['shellConfig']['command'], 'Write-Output ${literal}')
                    self.assertEqual(pane.terminal_launch()[0][-2:], ['-Command', 'Write-Output ${literal}'])
                    self.assertNotIn('TERMGRID_CMD_RAW', pane.terminal_launch()[1])
                    self.assertIsNone(pane.process)
                    draft = layout_runtime(state).config
                    self.assertEqual(draft.raw['workspaces'][0]['panes'][0]['startupCommand'], 'Write-Output ${literal}')
                    self.assertEqual(draft.panes[0]['command'][1:], ['-NoExit'])
                    with self.assertRaises(HTTPException):
                        await update_pane(state, pane_id, {'cwd': str(directory / 'missing'), 'revision': edited['revision']})
                    self.assertEqual((layout.read_bytes(), layout.stat().st_mtime_ns), before)
                    self.assertEqual((await bootstrap(state))['revision'], edited['revision'])

    async def test_start_reports_missing_configured_executable_without_launching(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            missing = str(Path(tmp) / 'removed.exe')
            pane = Pane({'id': 'shell', 'title': 'Shell', 'role': 'shell',
                         'command': [missing], 'cwd': tmp}, asyncio.get_running_loop())
            with patch.object(pane, 'start') as start:
                with self.assertRaisesRegex(RuntimeError, 'Executable does not exist'):
                    await start_pane(pane)
            start.assert_not_called()

    def test_launch_strips_reserved_bridge_values_from_recipe_environment(self):
        pane = Pane({'command': ['tool.exe'], 'env': {'termgrid_cmd_raw': 'junk',
                     'termgrid_bridge_token': 'junk', 'TERMGRID_BRIDGE_PORT': '1', 'FIXTURE_VALUE': 'present'}}, None)
        _, environment = pane.terminal_launch()
        self.assertEqual(environment['FIXTURE_VALUE'], 'present')
        self.assertFalse({'TERMGRID_CMD_RAW', 'TERMGRID_BRIDGE_TOKEN', 'TERMGRID_BRIDGE_PORT'}
                         .intersection(key.upper() for key in environment))


@unittest.skipUnless(os.environ.get('TERMGRID_TEST_CONPTY') == '1', 'isolated ConPTY test only')
class ShellExecutionTests(unittest.IsolatedAsyncioTestCase):
    async def test_catalog_shell_startup_commands_run_on_the_real_terminal(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            directory = Path(tmp)
            target = directory / 'quoted path.txt'
            target.write_text('TERMGRID_QUOTED_PROBE', encoding='utf-8')
            recipes = shell_recipes()
            for template, startup, markers in (
                ('prompt', f'type "{target}" & echo %TERMGRID_GENERIC_TEST_VALUE%',
                 [b'TERMGRID_QUOTED_PROBE', b'TERMGRID_EXPANDED_PROBE']),
                ('script', "Write-Output 'TERMGRID_POWERSHELL_PROBE'", [b'TERMGRID_POWERSHELL_PROBE']),
            ):
                with self.subTest(template=template):
                    config = write_layout(directory, [{'workspace': 'Shells', 'panes': [
                        {'template': template, 'name': 'Shell', 'startupCommand': startup, 'cwd': tmp},
                    ]}], recipes=recipes)
                    definition = load_layout(config, root=service.INSTALL_ROOT).panes[0]
                    pane = Pane(definition, asyncio.get_running_loop())
                    output = asyncio.Queue(maxsize=512)
                    pane.connections.subscribe(output)
                    try:
                        with patch.dict(os.environ, {'TERMGRID_GENERIC_TEST_VALUE': 'TERMGRID_EXPANDED_PROBE'}):
                            await start_pane(pane)
                        async with asyncio.timeout(15):
                            collected = b''
                            while not all(marker in collected for marker in markers):
                                kind, value = await output.get()
                                if kind == 'bytes':
                                    collected += value
                                elif kind == 'exit':
                                    self.fail('Shell exited before its startup output')
                    finally:
                        pane.stop()
                        if pane.job:
                            pane.job.close()
                        if pane.reader:
                            await asyncio.to_thread(pane.reader.join, 5)
