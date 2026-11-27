import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from backend import service

if __package__:
    from ._test_paths import TEMP
else:
    from _test_paths import TEMP



class ShellPaneTests(unittest.TestCase):
    def test_administrator_setting_is_validated_and_saved(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            old_data, old_panes = service.DATA, service.PANES
            service.DATA, service.PANES = Path(tmp), {}
            self.addCleanup(setattr, service, 'DATA', old_data)
            self.addCleanup(setattr, service, 'PANES', old_panes)
            (service.DATA / 'panes.json').write_text('[]', encoding='utf-8')
            request = {'kind': 'shell', 'name': 'Admin', 'shell': 'cmd', 'cwd': tmp, 'elevated': True}
            shells = [{'id': 'cmd', 'label': 'Command Prompt', 'executable': 'cmd.exe'}]
            with patch.object(service, 'available_shells', return_value=shells):
                result = asyncio.run(service.create_agent_pane(request))
                self.assertTrue(result['pane']['shellConfig']['elevated'])
                self.assertFalse(result['pane']['administrator'])
                with self.assertRaises(HTTPException):
                    asyncio.run(service.create_agent_pane({**request, 'elevated': 'true'}))
                with self.assertRaises(HTTPException):
                    asyncio.run(service.create_agent_pane({**request, 'other': True, 'command': 'echo x'}))
                with self.assertRaisesRegex(HTTPException, 'Administrator panes must be started manually'):
                    asyncio.run(service.create_agent_pane({**request, 'autoStart': True}))
            self.assertTrue(json.loads((service.DATA / 'panes.json').read_text())[0]['elevated'])

    def test_other_requires_command_and_preserves_type_on_edit(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            old_data, old_panes = service.DATA, service.PANES
            service.DATA, service.PANES = Path(tmp), {}
            self.addCleanup(setattr, service, 'DATA', old_data)
            self.addCleanup(setattr, service, 'PANES', old_panes)
            (service.DATA / 'panes.json').write_text('[]', encoding='utf-8')
            shells = [{'id': 'cmd', 'label': 'Command Prompt', 'executable': 'cmd.exe'}]
            request = {'kind': 'shell', 'name': 'Build', 'shell': 'cmd', 'cwd': tmp, 'other': True, 'command': 'echo hello'}
            with patch.object(service, 'available_shells', return_value=shells):
                for command in ('', '   '):
                    with self.assertRaises(HTTPException):
                        asyncio.run(service.create_agent_pane({**request, 'command': command}))
                created = asyncio.run(service.create_agent_pane(request))
                pane_id = created['pane']['id']
                self.assertTrue(created['pane']['shellConfig']['other'])
                with self.assertRaises(HTTPException):
                    asyncio.run(service.update_shell_pane(pane_id, {**request, 'other': False, 'command': ''}))
                updated = asyncio.run(service.update_shell_pane(pane_id, {**request, 'command': 'echo changed'}))
            self.assertTrue(updated['pane']['shellConfig']['other'])
            saved = json.loads((service.DATA / 'panes.json').read_text(encoding='utf-8'))[0]
            self.assertEqual(saved['env']['TERMGRID_CMD_RAW'], 'echo changed')

    def test_save_named_shell_with_command_without_starting(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            root = Path(tmp)
            old_data, old_panes = service.DATA, service.PANES
            service.DATA, service.PANES = root, {}
            self.addCleanup(setattr, service, 'DATA', old_data)
            self.addCleanup(setattr, service, 'PANES', old_panes)
            (root / 'panes.json').write_text('[]', encoding='utf-8')
            shells = [{'id': 'cmd', 'label': 'Command Prompt', 'executable': 'C:/Windows/System32/cmd.exe'}]
            with patch.object(service, 'available_shells', return_value=shells):
                result = asyncio.run(service.create_agent_pane({'kind': 'shell', 'name': ' Build ', 'shell': 'cmd', 'cwd': tmp, 'command': 'echo hello world', 'autoStart': True}))
            saved = json.loads((root / 'panes.json').read_text(encoding='utf-8'))
            self.assertEqual(saved[0]['title'], 'Build')
            self.assertEqual(saved[0]['command'], ['C:/Windows/System32/cmd.exe', '/d', '/s', '/q', '/k'])
            self.assertEqual(saved[0]['env']['TERMGRID_CMD_RAW'], 'echo hello world')
            self.assertTrue(saved[0]['autoStart'])
            self.assertEqual(result['pane']['status'], 'stopped')
            self.assertIsNone(service.PANES[result['pane']['id']].process)

    def test_edit_preserves_process_and_applies_to_next_start(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            old_data, old_panes = service.DATA, service.PANES
            service.DATA, service.PANES = Path(tmp), {}
            self.addCleanup(setattr, service, 'DATA', old_data)
            self.addCleanup(setattr, service, 'PANES', old_panes)
            (service.DATA / 'panes.json').write_text('[]', encoding='utf-8')
            shells = [{'id': 'cmd', 'label': 'Command Prompt', 'executable': 'cmd.exe'}]
            initial = {'kind': 'shell', 'name': 'One', 'shell': 'cmd', 'cwd': tmp, 'command': 'echo one'}
            with patch.object(service, 'available_shells', return_value=shells):
                created = asyncio.run(service.create_agent_pane(initial))
                pane = service.PANES[created['pane']['id']]
                running_process = object()
                pane.process = running_process
                updated = asyncio.run(service.update_shell_pane(pane.definition['id'], {**initial, 'name': 'Two', 'command': 'echo two'}))
            self.assertIs(pane.process, running_process)
            self.assertEqual(updated['pane']['title'], 'Two')
            self.assertEqual(updated['pane']['shellConfig']['command'], 'echo two')
            self.assertEqual(json.loads((service.DATA / 'panes.json').read_text())[0]['startupCommand'], 'echo two')

    def test_invalid_shell_or_directory_does_not_change_config(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            old = service.DATA
            service.DATA = Path(tmp)
            self.addCleanup(setattr, service, 'DATA', old)
            config = service.DATA / 'panes.json'
            config.write_text('[]', encoding='utf-8')
            good = {'kind': 'shell', 'name': 'Test', 'shell': 'cmd', 'cwd': tmp, 'command': '', 'autoStart': False}
            with patch.object(service, 'available_shells', return_value=[]):
                for request in (good, {**good, 'cwd': str(service.DATA / 'missing')}, {**good, 'name': '  '}, {**good, 'autoStart': 'yes'}):
                    with self.assertRaises(HTTPException):
                        asyncio.run(service.create_agent_pane(request))
                    self.assertEqual(config.read_text(encoding='utf-8'), '[]')

    def test_start_reports_missing_shell_without_launching(self):
        from backend.panes import Pane
        pane = Pane({'id': 'x', 'title': 'X', 'role': 'shell', 'shellType': 'cmd',
                     'command': ['old-path'], 'cwd': str(TEMP)}, None)
        with patch.object(service, 'available_shells', return_value=[]):
            with self.assertRaisesRegex(RuntimeError, 'not installed'):
                asyncio.run(service.start_pane(pane))
        self.assertIsNone(pane.process)

    def test_powershell_uses_noexit_and_explicit_command(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            old_data, old_panes = service.DATA, service.PANES
            service.DATA, service.PANES = Path(tmp), {}
            self.addCleanup(setattr, service, 'DATA', old_data)
            self.addCleanup(setattr, service, 'PANES', old_panes)
            (service.DATA / 'panes.json').write_text('[]', encoding='utf-8')
            shells = [{'id': 'powershell', 'label': 'PowerShell', 'executable': 'pwsh.exe'}]
            with patch.object(service, 'available_shells', return_value=shells):
                asyncio.run(service.create_agent_pane({'kind': 'shell', 'name': 'PS', 'shell': 'powershell', 'cwd': tmp, 'command': 'Get-Location'}))
            saved = json.loads((service.DATA / 'panes.json').read_text(encoding='utf-8'))
            self.assertEqual(saved[0]['command'], ['pwsh.exe', '-NoExit', '-Command', 'Get-Location'])
            self.assertFalse(saved[0]['autoStart'])

@unittest.skipUnless(os.environ.get('TERMGRID_TEST_CONPTY') == '1', 'isolated ConPTY test only')
class ShellExecutionTests(unittest.IsolatedAsyncioTestCase):
    async def test_cmd_startup_command_with_quoted_path(self):
        marker = 'TERMGRID_QUOTED_PATH_PROBE_382'
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            target = Path(tmp) / 'quoted path.txt'
            target.write_text(marker, encoding='utf-8')
            old_data, old_panes = service.DATA, service.PANES
            service.DATA, service.PANES = Path(tmp), {}
            try:
                (service.DATA / 'panes.json').write_text('[]', encoding='utf-8')
                created = await service.create_shell_pane({'name': 'Quoted', 'shell': 'cmd', 'cwd': tmp, 'other': True, 'command': f'type "{target}" & echo %TERMGRID_GENERIC_TEST_VALUE%'})
                pane = service.PANES[created['pane']['id']]
                queue = asyncio.Queue(maxsize=512)
                pane.clients.add(queue)
                try:
                    with patch.dict(os.environ, {'TERMGRID_GENERIC_TEST_VALUE': 'TERMGRID_ENV_EXPANDED_492'}):
                        pane.start()
                    async def find_output():
                        output = b''
                        while marker.encode() not in output or b'TERMGRID_ENV_EXPANDED_492' not in output:
                            kind, value = await queue.get()
                            if kind == 'bytes': output += value
                            if kind == 'exit': self.fail('Shell exited before quoted-path output')
                    await asyncio.wait_for(find_output(), 15)
                finally:
                    pane.stop()
                    if pane.job: pane.job.close()
                    if pane.reader: await asyncio.to_thread(pane.reader.join, 5)
            finally:
                service.DATA, service.PANES = old_data, old_panes

    async def test_installed_shells_execute_startup_command(self):
        marker = 'TERMGRID_SHELL_PROBE_729'
        shells = service.available_shells()
        self.assertTrue(any(item['id'] == 'cmd' for item in shells), 'Command Prompt not found')
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            old_data, old_panes = service.DATA, service.PANES
            service.DATA, service.PANES = Path(tmp), {}
            try:
                (service.DATA / 'panes.json').write_text('[]', encoding='utf-8')
                for shell in shells:
                    with self.subTest(shell=shell['id']):
                        command = 'echo ' + marker if shell['id'] == 'cmd' else "Write-Output '" + marker + "'"
                        created = await service.create_shell_pane({'name': shell['label'], 'shell': shell['id'], 'cwd': tmp, 'command': command})
                        pane = service.PANES[created['pane']['id']]
                        queue = asyncio.Queue(maxsize=512)
                        pane.clients.add(queue)
                        try:
                            pane.start()
                            async def find_output():
                                output = b''
                                while marker.encode() not in output:
                                    kind, value = await queue.get()
                                    if kind == 'bytes': output += value
                                    if kind == 'exit': self.fail('Shell exited before startup output')
                            await asyncio.wait_for(find_output(), 15)
                        finally:
                            pane.stop()
                            if pane.job: pane.job.close()
                            if pane.reader: await asyncio.to_thread(pane.reader.join, 5)
            finally:
                service.DATA, service.PANES = old_data, old_panes


if __name__ == '__main__':
    unittest.main()
