import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

from fastapi import HTTPException

from backend import service
from backend.layout_config import load_layout
from backend.state_io import write_text
from tests._test_paths import TEMP
from tests.layout_fixture import write_layout


class LayoutRuntimeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory(dir=TEMP)))
        self.layout = write_layout(self.directory, [
            {'workspace': 'Workers', 'panes': [{'template': 'terminal', 'names': ['Alpha', 'Beta']}]},
            {'workspace': 'Notes', 'panes': []},
        ])
        self.enterContext(patch.dict('os.environ', {'TERMGRID_INSTANCE_CONFIG': str(self.layout)}))
        self.enterContext(patch.object(service, 'DATA', self.directory))
        self.enterContext(patch.object(service, 'PANES', {}))
        self.enterContext(patch.object(service, 'start_automatic', new_callable=AsyncMock))

    def persisted(self):
        return load_layout(self.layout, root=service.ROOT)

    async def test_bootstrap_uses_selected_layout_even_with_invalid_sidecars(self):
        for name in ('panes.json', 'settings.json'):
            (self.directory / name).write_text('{invalid', encoding='utf-8')
        async with service.lifespan(service.app):
            boot = await service.bootstrap()
            self.assertEqual([pane['title'] for pane in boot['panes']], ['Alpha', 'Beta'])
            self.assertEqual(boot['catalogName'], 'templates.jsonc')
            self.assertEqual(boot['catalog'][0]['id'], 'terminal')
            self.assertTrue(boot['settings']['saveLayoutOnEdit'])
        for name in ('panes.json', 'settings.json'):
            self.assertEqual((self.directory / name).read_text(encoding='utf-8'), '{invalid')

    async def test_creation_saves_the_pane_and_workspace_and_rejects_stale_revision(self):
        async with service.lifespan(service.app):
            boot = await service.bootstrap()
            payload = {'workspaceId': 'new-space', 'workspaceName': 'New workspace', 'name': 'Big Bird 1',
                       'template': 'terminal', 'revision': boot['revision']}
            first, second = await asyncio.gather(service.create_pane(payload), service.create_pane(payload),
                                                 return_exceptions=True)
            self.assertNotEqual(first['revision'], boot['revision'])
            self.assertEqual(second.status_code, 409)
            self.assertEqual(second.detail['code'], 'layout_conflict')
            pane = first['pane']
            self.assertEqual(pane['title'], 'Big Bird 1')
            self.assertEqual(service.PANES[pane['id']].definition['command'][1:], ['Big Bird 1'])
            self.assertEqual(first['settings']['activeWorkspaceId'], 'new-space')
        persisted = self.persisted()
        self.assertEqual(persisted.workspaces[-1]['layout'], {pane['id']: {'x': 0, 'y': 0, 'w': 12, 'h': 12}})
        self.assertTrue(self.layout.read_text(encoding='utf-8').startswith('// Keep this layout note.'))

    async def test_rename_keeps_live_pane_object_and_updates_the_next_command(self):
        async with service.lifespan(service.app):
            boot = await service.bootstrap()
            pane = service.PANES['Alpha']
            process = Mock()
            process.isalive.return_value = True
            pane.process, pane.status = process, 'running'
            try:
                updated = await service.update_pane('Alpha', {'name': 'Big Bird 1', 'revision': boot['revision']})
                self.assertEqual(updated['pane']['id'], 'Alpha')
                self.assertIs(service.PANES['Alpha'], pane)
                self.assertIs(pane.process, process)
                self.assertEqual(pane.definition['command'][1:], ['Big Bird 1'])
                self.assertIn('Alpha', updated['settings']['workspaces'][0]['layout'])
            finally:
                pane.process = None
        async with service.lifespan(service.app):
            restarted = service.PANES['Alpha']
            self.assertEqual(restarted.definition['title'], 'Big Bird 1')
            self.assertEqual(restarted.definition['command'][1:], ['Big Bird 1'])

    async def test_rename_preserves_a_startup_dependency_written_as_the_old_name(self):
        write_layout(self.directory, [{'workspace': 'Workers', 'panes': [
            {'name': 'Primary Worker', 'template': 'terminal'},
            {'name': 'Follower', 'template': 'terminal', 'readyAfter': ['Primary Worker']},
        ]}])
        async with service.lifespan(service.app):
            boot = await service.bootstrap()
            primary = boot['panes'][0]['id']
            result = await service.update_pane(primary, {'name': 'Renamed worker', 'revision': boot['revision']})
            self.assertEqual(result['pane']['id'], primary)
            self.assertEqual(service.PANES['Follower'].definition['readyAfter'], [primary])
        saved = self.persisted()
        self.assertEqual(saved.raw['workspaces'][0]['panes'][1]['readyAfter'], [primary])
        self.assertEqual(saved.panes[0]['title'], 'Renamed worker')

    async def test_reordered_tabs_preserve_the_current_tab_when_selection_was_implicit(self):
        self.assertNotIn('activeWorkspace', self.persisted().raw)
        async with service.lifespan(service.app):
            boot = await service.bootstrap()
            settings = boot['settings']
            active = settings['activeWorkspaceId']
            settings['workspaces'].reverse()
            updated = await service.put_settings({'settings': settings, 'revision': boot['revision']})
            self.assertEqual(updated['settings']['activeWorkspaceId'], active)
            self.assertEqual(updated['settings']['workspaces'][0]['name'], 'Notes')
        self.assertEqual(self.persisted().raw['activeWorkspace'], active)

    async def test_save_on_edit_off_persists_preferences_without_saving_the_draft(self):
        async with service.lifespan(service.app):
            boot = await service.bootstrap()
            disabled = await service.put_settings({'settings': boot['settings'] | {'saveLayoutOnEdit': False},
                                                   'revision': boot['revision']})
            draft = await service.create_pane({'workspaceId': disabled['settings']['activeWorkspaceId'],
                                               'template': 'terminal', 'name': 'Session draft',
                                               'revision': disabled['revision']})
            preference = await service.put_settings({'settings': draft['settings'] | {'theme': 'dark'},
                                                    'revision': draft['revision']})
            persisted = self.persisted()
            self.assertFalse(persisted.settings['saveLayoutOnEdit'])
            self.assertEqual(persisted.settings['theme'], 'dark')
            self.assertEqual([pane['title'] for pane in persisted.panes], ['Alpha', 'Beta'])
            self.assertIn(draft['pane']['id'], preference['settings']['workspaces'][0]['layout'])
        async with service.lifespan(service.app):
            boot = await service.bootstrap()
            self.assertFalse(boot['settings']['saveLayoutOnEdit'])
            self.assertEqual([pane['title'] for pane in boot['panes']], ['Alpha', 'Beta'])
            draft = await service.create_pane({'workspaceId': boot['settings']['activeWorkspaceId'],
                                               'template': 'terminal', 'name': 'Keep me', 'revision': boot['revision']})
            saved = await service.put_settings({'settings': draft['settings'] | {'saveLayoutOnEdit': True},
                                               'revision': draft['revision']})
            self.assertNotEqual(saved['revision'], draft['revision'])
            self.assertEqual([pane['title'] for pane in self.persisted().panes], ['Alpha', 'Beta', 'Keep me'])

    async def test_external_edit_between_validation_and_replace_preserves_the_edit_and_revision(self):
        async with service.lifespan(service.app):
            boot = await service.bootstrap()
            external = self.layout.read_bytes() + b'\n// External edit\n'

            def interleave(path, text, *, before_replace):
                self.layout.write_bytes(external)
                return write_text(path, text, before_replace=before_replace)

            with patch('backend.layout_runtime.write_text', side_effect=interleave), self.assertRaises(HTTPException) as error:
                await service.update_pane('Alpha', {'name': 'Conflicting edit', 'revision': boot['revision']})
            self.assertEqual(error.exception.status_code, 409)
            self.assertEqual(error.exception.detail['revision'], boot['revision'])
            self.assertEqual(self.layout.read_bytes(), external)
            self.assertEqual((await service.bootstrap())['panes'], boot['panes'])

    async def test_session_navigation_uses_loaded_layout_after_external_edits(self):
        write_layout(self.directory, [{'workspace': 'Workers', 'panes': ['terminal']},
                                      {'workspace': 'Notes', 'panes': []}],
                     settings={'saveLayoutOnEdit': False})
        catalog = self.directory / 'templates.jsonc'
        async with service.lifespan(service.app):
            boot = await service.bootstrap()
            settings = boot['settings']
            first, second = [space['id'] for space in settings['workspaces']]
            layout_bytes = self.layout.read_bytes() + b'\n// External layout edit\n'
            catalog_bytes = b'{incomplete external catalog edit'
            self.layout.write_bytes(layout_bytes)
            catalog.write_bytes(catalog_bytes)

            with patch('backend.layout_runtime.write_text') as write:
                switched = await service.put_settings({'settings': settings | {'activeWorkspaceId': second},
                                                       'revision': boot['revision']})
                self.assertEqual(switched['settings']['activeWorkspaceId'], second)
                self.assertNotEqual(switched['revision'], boot['revision'])
                with self.assertRaises(HTTPException) as stale:
                    await service.put_settings({'settings': settings, 'revision': boot['revision']})
                self.assertEqual(stale.exception.status_code, 409)
                self.assertIn('another tab', stale.exception.detail['message'])

                back = await service.put_settings({'settings': settings, 'revision': switched['revision']})
                self.assertEqual(back['settings']['activeWorkspaceId'], first)
                self.assertNotEqual(back['revision'], switched['revision'])
                for changes in ({'theme': 'dark'}, {'saveLayoutOnEdit': True}):
                    with self.subTest(changes=changes), self.assertRaises(HTTPException) as conflict:
                        await service.put_settings({'settings': back['settings'] | changes,
                                                    'revision': back['revision']})
                    self.assertEqual(conflict.exception.status_code, 409)
                    self.assertIn('edited on disk', conflict.exception.detail['message'])
                write.assert_not_called()
            self.assertEqual((await service.bootstrap())['revision'], back['revision'])
            self.assertEqual(self.layout.read_bytes(), layout_bytes)
            self.assertEqual(catalog.read_bytes(), catalog_bytes)

    async def test_navigation_with_save_enabled_rejects_external_catalog_edit(self):
        catalog = self.directory / 'templates.jsonc'
        async with service.lifespan(service.app):
            boot = await service.bootstrap()
            settings = boot['settings']
            notes = settings['workspaces'][1]['id']
            layout_bytes = self.layout.read_bytes()
            catalog_bytes = catalog.read_bytes() + b'\n// External catalog edit\n'
            catalog.write_bytes(catalog_bytes)

            with patch('backend.layout_runtime.write_text') as write, self.assertRaises(HTTPException) as conflict:
                await service.put_settings({'settings': settings | {'activeWorkspaceId': notes},
                                            'revision': boot['revision']})
            self.assertEqual(conflict.exception.status_code, 409)
            self.assertIn('edited on disk', conflict.exception.detail['message'])
            write.assert_not_called()
            self.assertEqual((await service.bootstrap())['revision'], boot['revision'])
            self.assertEqual(self.layout.read_bytes(), layout_bytes)
            self.assertEqual(catalog.read_bytes(), catalog_bytes)

    async def test_workspace_layout_options_are_independent_and_follow_layout_save(self):
        async with service.lifespan(service.app):
            boot = await service.bootstrap()
            settings = boot['settings']
            workers, notes = settings['workspaces']
            canonical = workers['layout'].copy()
            workers.update(layoutStyle='columns', minColumnWidthPx=405, minRowHeightPx=255)
            notes['layoutStyle'] = 'rows'
            settings['saveLayoutOnEdit'] = False
            draft = await service.put_settings({'settings': settings, 'revision': boot['revision']})
            self.assertEqual(draft['settings']['workspaces'], [workers, notes])
            self.assertNotIn('layoutStyle', self.persisted().raw['workspaces'][0])
            with self.assertRaises(HTTPException) as stale:
                await service.put_settings({'settings': settings, 'revision': boot['revision']})
            self.assertEqual(stale.exception.detail['code'], 'layout_conflict')

            settings['saveLayoutOnEdit'] = True
            saved = await service.put_settings({'settings': settings, 'revision': draft['revision']})
            self.assertEqual(self.persisted().workspaces, [workers, notes])
            self.assertTrue(self.layout.read_text(encoding='utf-8').startswith('// Keep this layout note.'))
            workers['layoutStyle'] = 'auto-retile'
            del workers['minColumnWidthPx']
            reset = await service.put_settings({'settings': settings, 'revision': saved['revision']})
            reset_worker = reset['settings']['workspaces'][0]
            self.assertEqual(reset_worker['layout'], canonical)
            self.assertEqual(reset_worker['minRowHeightPx'], 255)
            self.assertNotIn('layoutStyle', reset_worker)
            self.assertNotIn('minColumnWidthPx', reset_worker)
        async with service.lifespan(service.app):
            self.assertEqual((await service.bootstrap())['settings']['workspaces'], [reset_worker, notes])

    async def test_invalid_workspace_layout_options_do_not_change_the_revision(self):
        async with service.lifespan(service.app):
            boot = await service.bootstrap()
            settings = boot['settings']
            workspace = settings['workspaces'][0]
            for key, value in [('layoutStyle', 'grid'), ('minColumnWidthPx', True), ('minRowHeightPx', 1.5)]:
                with self.subTest(key=key), self.assertRaises(HTTPException) as invalid:
                    await service.put_settings({'settings': settings | {
                        'workspaces': [workspace | {key: value}, settings['workspaces'][1]],
                    }, 'revision': boot['revision']})
                self.assertEqual(invalid.exception.status_code, 400)
                self.assertIn(key, invalid.exception.detail)
            self.assertEqual((await service.bootstrap())['revision'], boot['revision'])

    async def test_closing_a_workspace_preserves_ownership_of_its_running_pane(self):
        async with service.lifespan(service.app):
            boot = await service.bootstrap()
            pane = service.PANES['Alpha']
            process = Mock()
            process.isalive.return_value = True
            pane.process, pane.status = process, 'running'
            try:
                notes = boot['settings']['workspaces'][-1]
                updated = boot['settings'] | {'workspaces': [notes], 'activeWorkspaceId': notes['id']}
                await service.put_settings({'settings': updated, 'revision': boot['revision']})
                self.assertIs(service.PANES['Alpha'], pane)
                self.assertEqual((await service.bootstrap())['panes'], [])
                self.assertEqual(self.persisted().panes, [])
                with self.assertRaises(HTTPException) as error:
                    await service.pane_action('Alpha', 'restart')
                self.assertEqual(error.exception.status_code, 404)
            finally:
                pane.process = None
            await service.bootstrap()
            self.assertNotIn('Alpha', service.PANES)
