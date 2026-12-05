import asyncio
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

from fastapi import HTTPException

from backend import service
from backend.layout_config import LayoutConfigError, load_layout
from backend.layout_runtime import LayoutConflict, LayoutRuntime
from backend.paths import select_layout
from backend.state_io import write_bytes, write_text
from tests._test_paths import ROOT, TEMP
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
        self.enterContext(patch.object(service, 'LayoutRuntime', side_effect=self.make_runtime))
        self.enterContext(patch.object(service, 'PANES', {}))
        self.enterContext(patch.object(service, 'start_automatic', new_callable=AsyncMock))

    def make_runtime(self, path, root):
        return LayoutRuntime(path, root, session_dir=self.directory)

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

    async def test_rename_keeps_group_titles_expressions_and_stable_ids(self):
        write_layout(self.directory, [{'workspace': 'Workers', 'panes': [
            {'template': 'terminal', 'names': ['Karpov', '${TG_JOB_TITLE_PEER}'], 'job_title': 'Backup',
             'args': ['${name}', '${job_title}']},
            {'template': 'terminal', 'name': 'Kasparov', 'id': 'ReviewerPane', 'job_title': 'Reviewer'},
        ]}])
        self.enterContext(patch.dict('os.environ', {'TG_JOB_TITLE_PEER': 'Peer'}))
        async with service.lifespan(service.app):
            boot = await service.bootstrap()
            await service.update_pane('Karpov', {'name': 'Renamed backup', 'revision': boot['revision']})
        saved = self.persisted()
        first, peer, reviewer = saved.raw['workspaces'][0]['panes']
        self.assertEqual(('Karpov', 'Renamed backup', 'Backup'), (first['id'], first['name'], first['job_title']))
        self.assertEqual(('${TG_JOB_TITLE_PEER}', 'Backup'), (peer['name'], peer['job_title']))
        self.assertEqual(('ReviewerPane', 'Reviewer'), (reviewer['id'], reviewer['job_title']))
        self.assertEqual(['${name}', '${job_title}'], first['args'])
        self.assertEqual(['Renamed backup', 'Backup'], saved.panes[0]['command'][1:])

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


class PersonalLayoutTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=TEMP))).resolve()
        self.layouts = self.root / 'config' / 'layouts'
        self.layouts.parent.mkdir()
        shutil.copyfile(ROOT / 'config' / 'default.template.jsonc', self.layouts.parent / 'default.template.jsonc')
        self.shipped = self.layouts.parent / 'default.jsonc'
        self.shipped.write_text('// Keep the shipped note.\n{"workspaces":[{"workspace":"Empty","panes":[]}]}\n',
                                encoding='utf-8')
        self.personal = self.layouts / 'default.local.jsonc'
        self.enterContext(patch.dict(os.environ))
        for key in ('TERMGRID_INSTANCE_CONFIG', 'TERMGRID_PROFILE'):
            os.environ.pop(key, None)

    def save(self, runtime, **changes):
        runtime.commit(runtime.settings_update(runtime.settings() | changes))

    def test_first_settings_save_forks_once_and_preserves_profile_and_comments(self):
        runtime = LayoutRuntime(select_layout(self.root), self.root)
        self.assertEqual(runtime.path, self.shipped)
        boot_revision = runtime.revision
        shipped_bytes = self.shipped.read_bytes()
        self.save(runtime)
        self.assertEqual(runtime.revision, boot_revision)
        self.assertFalse(self.personal.exists())

        self.save(runtime, theme='dark', saveLayoutOnEdit=False)
        self.assertEqual(self.shipped.read_bytes(), shipped_bytes)
        self.assertEqual(runtime.path, self.shipped)
        self.assertEqual(runtime.disk_config.path, self.personal)
        self.assertEqual(runtime.config.data_dir, self.root / 'data' / 'default')
        self.assertTrue(self.personal.read_text(encoding='utf-8').startswith('// Keep the shipped note.'))
        self.assertFalse(runtime.session_path.exists())
        with self.assertRaisesRegex(LayoutConflict, 'another tab'):
            runtime.check_revision(boot_revision)

        self.assertEqual(select_layout(self.root), self.personal)
        restarted = LayoutRuntime(select_layout(self.root), self.root)
        self.assertEqual(restarted.config.profile, 'default')
        self.assertEqual(restarted.settings()['theme'], 'dark')
        self.assertFalse(restarted.settings()['saveLayoutOnEdit'])
        self.save(runtime, theme='light')
        self.assertEqual(runtime.path, self.shipped)
        self.assertEqual(load_layout(self.personal, root=self.root).settings['theme'], 'light')

    def test_concurrent_first_save_preserves_the_first_personal_file(self):
        runtime = LayoutRuntime(self.shipped, self.root)
        second = LayoutRuntime(self.shipped, self.root)
        revision = second.revision
        interleaved = False

        def interleave(path, content, *, before_replace, replace):
            nonlocal interleaved
            if not interleaved:
                interleaved = True
                self.save(second, theme='light')
            return write_bytes(path, content, before_replace=before_replace, replace=replace)

        with patch('backend.layout_runtime.write_bytes', side_effect=interleave):
            with self.assertRaisesRegex(LayoutConflict, 'already exists'):
                self.save(runtime, theme='dark')
        self.assertEqual(load_layout(self.personal, root=self.root).settings['theme'], 'light')
        self.assertNotEqual(second.revision, revision)
        self.assertEqual(runtime.disk_config.path, self.shipped)

    def test_invalid_personal_file_is_reported_and_preserved(self):
        invalid = b'{broken config'
        self.layouts.mkdir()
        self.personal.write_bytes(invalid)
        self.assertEqual(select_layout(self.root), self.personal)
        with self.assertRaises(LayoutConfigError) as error:
            LayoutRuntime(select_layout(self.root), self.root)
        self.assertEqual(error.exception.path, self.personal)
        self.assertEqual(self.personal.read_bytes(), invalid)

    def test_navigation_keeps_the_shipped_preset_until_a_real_save(self):
        self.shipped.write_text(json.dumps({'workspaces': [
            {'workspace': 'First', 'panes': []}, {'workspace': 'Second', 'panes': []},
        ]}), encoding='utf-8')
        runtime = LayoutRuntime(self.shipped, self.root)
        startup, selected = [space['id'] for space in runtime.config.workspaces]
        original = self.shipped.read_bytes()

        self.save(runtime, activeWorkspaceId=selected)
        self.assertFalse(self.personal.exists())
        self.assertEqual(self.shipped.read_bytes(), original)
        self.assertEqual(LayoutRuntime(self.shipped, self.root).settings()['activeWorkspaceId'], selected)

        self.save(runtime, fontSize=18)
        self.assertEqual(self.shipped.read_bytes(), original)
        self.assertEqual(load_layout(self.personal, root=self.root).settings['activeWorkspaceId'], startup)
        restarted = LayoutRuntime(select_layout(self.root), self.root)
        self.assertEqual(restarted.settings()['activeWorkspaceId'], selected)

    def test_external_edit_after_first_save_checks_the_personal_file(self):
        runtime = LayoutRuntime(self.shipped, self.root)
        self.save(runtime, theme='dark')
        revision = runtime.revision
        external = self.personal.read_bytes() + b'// external personal edit\n'
        self.personal.write_bytes(external)
        with self.assertRaisesRegex(LayoutConflict, 'edited on disk'):
            self.save(runtime, theme='light')
        self.assertEqual(runtime.revision, revision)
        self.assertEqual(self.personal.read_bytes(), external)

    def test_explicit_external_default_name_keeps_its_own_save_target(self):
        outside = self.root / 'external'
        outside.mkdir()
        layout = write_layout(outside, [{'workspace': 'Explicit', 'panes': []}])
        explicit = layout.with_name('default.jsonc')
        layout.rename(explicit)
        runtime = LayoutRuntime(select_layout(self.root, explicit), self.root)
        self.save(runtime, fontSize=19)
        self.assertEqual(runtime.disk_config.path, explicit)
        self.assertEqual(load_layout(explicit, root=self.root).settings['fontSize'], 19)
        self.assertFalse(self.personal.exists())

    def test_session_selection_survives_restart_separately_from_layout(self):
        layout = write_layout(self.root, [
            {'workspace': 'Workers', 'panes': [{'template': 'terminal', 'name': 'Alpha'}], 'maximized': 'Alpha'},
            {'workspace': 'Notes', 'panes': []},
        ])
        runtime = LayoutRuntime(layout, self.root)
        first, second = runtime.settings()['workspaces']
        self.assertEqual(first['maximized'], 'Alpha')
        original = layout.read_bytes()
        self.save(runtime, activeWorkspaceId=second['id'], workspaces=[first | {'maximized': None}, second])
        self.assertEqual(layout.read_bytes(), original)
        self.assertEqual(runtime.settings()['activeWorkspaceId'], second['id'])
        self.assertIsNone(runtime.settings()['workspaces'][0]['maximized'])
        self.assertEqual(LayoutRuntime(layout, self.root).settings(), runtime.settings())

        self.save(runtime, saveLayoutOnEdit=False)
        self.save(runtime, activeWorkspaceId=first['id'], workspaces=[first, second])
        self.assertEqual(runtime.settings()['activeWorkspaceId'], first['id'])
        restarted = LayoutRuntime(layout, self.root)
        self.assertEqual(restarted.settings()['activeWorkspaceId'], second['id'])
        self.assertIsNone(restarted.settings()['workspaces'][0]['maximized'])
        self.assertEqual(load_layout(layout, root=self.root).settings['activeWorkspaceId'], first['id'])
        self.assertEqual(load_layout(layout, root=self.root).workspaces[0]['maximized'], 'Alpha')

        record = json.loads(restarted.session_path.read_text(encoding='utf-8'))
        record.update(activeWorkspaceId='missing', maximized={first['id']: 'missing'})
        restarted.session_path.write_text(json.dumps(record), encoding='utf-8')
        restored = LayoutRuntime(layout, self.root)
        self.assertEqual(restored.settings()['activeWorkspaceId'], first['id'])
        self.assertEqual(restored.settings()['workspaces'][0]['maximized'], 'Alpha')

    def test_session_only_write_failure_preserves_selection_and_revision(self):
        layout = write_layout(self.root, [{'workspace': 'First', 'panes': []}, {'workspace': 'Second', 'panes': []}])
        runtime = LayoutRuntime(layout, self.root)
        boot = runtime.settings()
        revision = runtime.revision
        with patch('backend.layout_runtime.write_text', side_effect=PermissionError), self.assertRaises(PermissionError):
            self.save(runtime, activeWorkspaceId=boot['workspaces'][1]['id'])
        self.assertEqual(runtime.settings(), boot)
        self.assertEqual(runtime.revision, revision)

    def test_selection_record_is_bound_to_its_profile_and_layout_version(self):
        workspaces = [{'workspace': 'First', 'panes': []}, {'workspace': 'Second', 'panes': []}]
        layout = write_layout(self.root, workspaces, profile='one')
        runtime = LayoutRuntime(layout, self.root)
        startup, selected = [space['id'] for space in runtime.config.workspaces]
        self.save(runtime, activeWorkspaceId=selected)
        other_root = self.root / 'other'
        other_root.mkdir()
        other = LayoutRuntime(write_layout(other_root, workspaces, profile='two'), self.root)
        self.assertNotEqual(runtime.session_path.parent, other.session_path.parent)
        self.assertEqual(other.settings()['activeWorkspaceId'], startup)
        revision = layout.read_bytes() + b'\n// Operator layout revision\n'
        layout.write_bytes(revision)
        self.assertEqual(LayoutRuntime(layout, self.root).settings()['activeWorkspaceId'], startup)
        self.assertEqual(layout.read_bytes(), revision)
