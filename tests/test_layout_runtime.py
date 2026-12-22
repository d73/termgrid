import asyncio
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from fastapi import HTTPException

from backend import app_factory, service
from backend.api.dependencies import layout_runtime
from backend.api.pane_routes import create_pane, pane_action, update_pane
from backend.api.settings_routes import bootstrap, put_settings
from backend.app_factory import lifespan
from backend.layout_config import LayoutConfigError, load_layout
from backend.layout_runtime import LayoutConflict, LayoutRuntime
from backend.paths import select_layout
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
        self.enterContext(patch.object(app_factory, 'LayoutRuntime', side_effect=self.make_runtime))
        self.app = service.create_app()
        self.state = self.app.state.termgrid
        self.enterContext(patch.object(app_factory, 'start_automatic', new_callable=AsyncMock))

    def make_runtime(self, path, root):
        return LayoutRuntime(path, root, session_dir=self.directory)

    def test_restore_previous_selection_and_save_only_under_config(self):
        root = self.directory
        (root / 'config').mkdir(exist_ok=True)
        shutil.copy2(ROOT / 'config/default.template.jsonc', root / 'config')
        runtime = LayoutRuntime(self.layout, root)
        original = runtime.selection(runtime.config)
        previous = original | {'activeWorkspaceId': runtime.config.workspaces[1]['id']}
        legacy = root / 'data/generic/layout-session.json'
        legacy.parent.mkdir(parents=True)
        saved = json.dumps(runtime.session_identity(runtime.config) | previous)
        legacy.write_text(saved)
        restored = LayoutRuntime(self.layout, root)
        self.assertEqual(restored.selection(restored.config), previous)
        restored.save_session(restored.disk_config, original)
        self.assertTrue((root / 'config/state/generic/layout-session.json').is_file())
        self.assertEqual(legacy.read_text(), saved)
        self.assertEqual(LayoutRuntime(self.layout, root).last_selection, original)

    def persisted(self):
        return load_layout(self.layout, root=service.INSTALL_ROOT)

    async def test_create_builder_workspace(self):
        async with lifespan(self.app):
            boot = await bootstrap(self.state)
            settings = boot['settings']
            builder = {'id': 'design', 'name': 'Design', 'type': 'web', 'layout': {},
                       'url': 'termgrid://team-builder'}
            settings['workspaces'].append(builder)
            settings['activeWorkspaceId'] = 'design'
            await put_settings(self.state, {'settings': settings, 'revision': boot['revision']})
            saved = (await bootstrap(self.state))['settings']
            self.assertEqual(saved['activeWorkspaceId'], 'design')
            self.assertEqual(saved['workspaces'][-1]['url'], builder['url'])

    async def test_close_web_workspace_preserves_authored_layout(self):
        write_layout(self.directory, [
            {'workspace': 'Chat', 'id': 'chat', 'type': 'web', 'url': 'https://example.org'},
            {'workspace': 'Workers', 'id': 'workers', 'panes': [{'template': 'terminal', 'name': 'Alpha'}]},
        ])
        original = self.layout.read_bytes()
        async with lifespan(self.app):
            boot = await bootstrap(self.state)
            settings = boot['settings']
            settings['workspaces'].pop(0)
            settings['activeWorkspaceId'] = 'workers'
            await put_settings(self.state, {'settings': settings, 'revision': boot['revision']})
            current = await bootstrap(self.state)
            self.assertEqual(current['settings']['workspaces'], settings['workspaces'])
            self.assertEqual(current['settings']['activeWorkspaceId'], 'workers')
            self.assertEqual([pane['title'] for pane in current['panes']], ['Alpha'])
            self.assertEqual(self.layout.read_bytes(), original)

    async def test_bootstrap_uses_selected_layout_even_with_invalid_sidecars(self):
        for name in ('panes.json', 'settings.json'):
            (self.directory / name).write_text('{invalid', encoding='utf-8')
        async with lifespan(self.app):
            boot = await bootstrap(self.state)
            self.assertEqual([pane['title'] for pane in boot['panes']], ['Alpha', 'Beta'])
            self.assertEqual(boot['catalogName'], 'templates.jsonc')
            self.assertEqual(boot['catalog'][0]['id'], 'terminal')
            self.assertNotIn('saveLayoutOnEdit', boot['settings'])
        for name in ('panes.json', 'settings.json'):
            self.assertEqual((self.directory / name).read_text(encoding='utf-8'), '{invalid')

    async def test_whitespace_is_rejected_only_for_new_or_changed_pane_names(self):
        write_layout(self.directory, [{"workspace": "Team A", "panes": [
            {"name": "Old name", "id": "old", "template": "terminal"},
        ]}])
        async with lifespan(self.app):
            boot = await bootstrap(self.state)
            for name in ("codex 2", " codex", "codex ", "codex\u00a02"):
                changes = {"name": name, "revision": boot["revision"]}
                with self.assertRaises(HTTPException) as error:
                    await create_pane(self.state, changes | {
                        "workspaceId": boot["settings"]["activeWorkspaceId"], "template": "terminal"})
                self.assertEqual(400, error.exception.status_code)
                with self.assertRaises(HTTPException):
                    await update_pane(self.state, "old", changes)
            result = await update_pane(self.state, "old", {
                "name": "Old name", "revision": boot["revision"], "autoStart": True})
            self.assertEqual("Old name", result["pane"]["title"])

    async def test_creation_adds_a_session_pane_and_workspace_and_rejects_stale_revision(self):
        async with lifespan(self.app):
            boot = await bootstrap(self.state)
            payload = {'workspaceId': 'new-space', 'workspaceName': 'New workspace', 'name': 'BigBird1',
                       'template': 'terminal', 'revision': boot['revision']}
            first, second = await asyncio.gather(create_pane(self.state, payload), create_pane(self.state, payload),
                                                 return_exceptions=True)
            self.assertNotEqual(first['revision'], boot['revision'])
            self.assertEqual(second.status_code, 409)
            self.assertEqual(second.detail['code'], 'layout_conflict')
            pane = first['pane']
            self.assertEqual(pane['title'], 'BigBird1')
            self.assertEqual(self.state.panes[pane['id']].definition['command'][1:], ['BigBird1'])
            self.assertEqual(first['settings']['activeWorkspaceId'], 'new-space')
            self.assertEqual(first['settings']['workspaces'][-1]['layout'],
                             {pane['id']: {'x': 0, 'y': 0, 'w': 12, 'h': 12}})
        self.assertEqual([space['name'] for space in self.persisted().workspaces], ['Workers', 'Notes'])

    async def test_pane_editor_scopes_titles_and_keeps_untouched_declarations_and_profile_bytes(self):
        agent = {"executable": sys.executable, "args": ["${job_title}"], "autoStart": False}
        untouched = {"template": "worker", "names": ["Alpha", "Beta"], "job_title": "builder"}
        self.layout = write_layout(self.directory, [
            {"workspace": "Workers", "panes": [
                untouched, {"template": "worker", "name": "One", "job_title": "QA"},
                {"template": "worker", "name": "Repair"},
            ]},
            {"workspace": "Leads", "panes": [{"template": "leader", "name": "Lead", "job_title": "Architect"}]},
        ], recipes={"worker": agent, "leader": agent, "unused": agent})
        self.enterContext(patch.dict("os.environ", {"job_title": "Fallback"}))
        source = self.layout.read_bytes()
        async with lifespan(self.app):
            boot = await bootstrap(self.state)
            choices = {recipe["id"]: recipe["jobTitles"] for recipe in boot["catalog"] if recipe["usesJobTitle"]}
            self.assertEqual({"worker": ["builder", "QA"], "leader": ["Architect"], "unused": []}, choices)
            existing = {pane["title"]: pane for pane in boot["panes"]}
            self.assertEqual("builder", existing["Alpha"]["job_title"])
            self.assertNotIn("job_title", existing["Repair"])
            payload = {"workspaceId": boot["settings"]["activeWorkspaceId"], "name": "Newpane",
                       "template": "worker", "revision": boot["revision"]}
            for invalid in ({}, {"job_title": "Architect"}, {"job_title": "qa"}):
                with self.assertRaises(HTTPException) as rejected:
                    await create_pane(self.state, payload | invalid)
                self.assertEqual(400, rejected.exception.status_code)
            created = await create_pane(self.state, payload | {"job_title": "QA"})
            self.assertEqual("QA", created["pane"]["job_title"])
            repaired = await update_pane(self.state, existing["Repair"]["id"],
                                                  {"job_title": "builder", "revision": created["revision"]})
            self.assertEqual("builder", repaired["pane"]["job_title"])
            runtime = layout_runtime(self.state)
            entries = runtime.config.raw["workspaces"][0]["panes"]
            self.assertEqual(untouched, entries[0])
            self.assertEqual("QA", entries[-1]["job_title"])
            self.assertEqual("builder", next(pane for pane in runtime.config.panes
                                             if pane["title"] == "Repair")["command"][-1])
        self.assertEqual(source, self.layout.read_bytes())

    async def test_rename_keeps_live_pane_object_and_updates_the_next_command(self):
        async with lifespan(self.app):
            boot = await bootstrap(self.state)
            pane = self.state.panes['Alpha']
            process = Mock()
            process.isalive.return_value = True
            pane.process = process
            pane.lifecycle.running()
            try:
                updated = await update_pane(self.state, 'Alpha', {'name': 'BigBird1', 'revision': boot['revision']})
                self.assertEqual(updated['pane']['id'], 'Alpha')
                self.assertIs(self.state.panes['Alpha'], pane)
                self.assertIs(pane.process, process)
                self.assertEqual(pane.definition['command'][1:], ['BigBird1'])
                self.assertIn('Alpha', updated['settings']['workspaces'][0]['layout'])
            finally:
                pane.process = None
        async with lifespan(self.app):
            restarted = self.state.panes['Alpha']
            self.assertEqual(restarted.definition['title'], 'BigBird1')
            self.assertEqual(restarted.definition['command'][1:], ['BigBird1'])

    async def test_rename_preserves_a_startup_dependency_written_as_the_old_name(self):
        write_layout(self.directory, [{'workspace': 'Workers', 'panes': [
            {'name': 'Primary Worker', 'template': 'terminal'},
            {'name': 'Follower', 'template': 'terminal', 'readyAfter': ['Primary Worker']},
        ]}])
        async with lifespan(self.app):
            boot = await bootstrap(self.state)
            primary = boot['panes'][0]['id']
            result = await update_pane(self.state, primary, {'name': 'Renamedworker', 'revision': boot['revision']})
            self.assertEqual(result['pane']['id'], primary)
            self.assertEqual(self.state.panes['Follower'].definition['readyAfter'], [primary])
            draft = layout_runtime(self.state).config
            self.assertEqual(draft.raw['workspaces'][0]['panes'][1]['readyAfter'], [primary])
            self.assertEqual(draft.panes[0]['title'], 'Renamedworker')

    async def test_rename_keeps_group_titles_expressions_and_stable_ids(self):
        write_layout(self.directory, [{'workspace': 'Workers', 'panes': [
            {'template': 'terminal', 'names': ['Karpov', '${TG_JOB_TITLE_PEER}'], 'job_title': 'Backup',
             'args': ['${name}', '${job_title}']},
            {'template': 'terminal', 'name': 'Kasparov', 'id': 'ReviewerPane', 'job_title': 'Reviewer'},
        ]}])
        self.enterContext(patch.dict('os.environ', {'TG_JOB_TITLE_PEER': 'Peer'}))
        async with lifespan(self.app):
            boot = await bootstrap(self.state)
            await update_pane(self.state, 'Karpov', {'name': 'Renamedbackup', 'revision': boot['revision']})
            draft = layout_runtime(self.state).config
            first, peer, reviewer = draft.raw['workspaces'][0]['panes']
            self.assertEqual(('Karpov', 'Renamedbackup', 'Backup'), (first['id'], first['name'], first['job_title']))
            self.assertEqual(('${TG_JOB_TITLE_PEER}', 'Backup'), (peer['name'], peer['job_title']))
            self.assertEqual(('ReviewerPane', 'Reviewer'), (reviewer['id'], reviewer['job_title']))
            self.assertEqual(['${name}', '${job_title}'], first['args'])
            self.assertEqual(['Renamedbackup', 'Backup'], draft.panes[0]['command'][1:])

    async def test_reordered_tabs_preserve_the_current_tab_when_selection_was_implicit(self):
        self.assertNotIn('activeWorkspace', self.persisted().raw)
        async with lifespan(self.app):
            boot = await bootstrap(self.state)
            settings = boot['settings']
            active = settings['activeWorkspaceId']
            settings['workspaces'].reverse()
            updated = await put_settings(self.state, {'settings': settings, 'revision': boot['revision']})
            self.assertEqual(updated['settings']['activeWorkspaceId'], active)
            self.assertEqual(updated['settings']['workspaces'][0]['name'], 'Notes')
        self.assertNotIn('activeWorkspace', self.persisted().raw)

    async def test_preferences_and_pane_edits_survive_restart(self):
        before = (self.layout.read_bytes(), self.layout.stat().st_mtime_ns)
        async with lifespan(self.app):
            boot = await bootstrap(self.state)
            enabled = await put_settings(self.state, {'settings': boot['settings'],
                                                  'revision': boot['revision']})
            self.assertEqual(enabled['revision'], boot['revision'])
            draft = await create_pane(self.state, {'workspaceId': enabled['settings']['activeWorkspaceId'],
                                               'template': 'terminal', 'name': 'Sessiondraft',
                                               'revision': enabled['revision']})
            result = await put_settings(self.state, {'settings': draft['settings'] | {
                'theme': 'dark',
            }, 'revision': draft['revision']})
            self.assertEqual(result['settings']['theme'], 'dark')
            self.assertNotIn('saveLayoutOnEdit', result['settings'])
            self.assertIn(draft['pane']['id'], result['settings']['workspaces'][0]['layout'])
            self.assertEqual((self.layout.read_bytes(), self.layout.stat().st_mtime_ns), before)
        async with lifespan(self.app):
            restarted = await bootstrap(self.state)
            self.assertEqual(restarted['settings']['theme'], 'dark')
            self.assertEqual([pane['title'] for pane in restarted['panes']], ['Alpha', 'Beta', 'Sessiondraft'])
        self.assertEqual((self.layout.read_bytes(), self.layout.stat().st_mtime_ns), before)

    async def test_reject_edits_after_external_layout_and_catalog_changes(self):
        catalog = self.directory / 'templates.jsonc'
        async with lifespan(self.app):
            boot = await bootstrap(self.state)
            layout_bytes = self.layout.read_bytes().replace(b'"Workers"', b'"Operator edit"')
            catalog_bytes = catalog.read_bytes() + b'\n// External catalog edit\n'
            self.layout.write_bytes(layout_bytes)
            catalog.write_bytes(catalog_bytes)
            timestamps = [path.stat().st_mtime_ns for path in (self.layout, catalog)]
            with self.assertRaises(HTTPException) as rejected:
                await update_pane(self.state, 'Alpha', {'name': 'Sessiontitle', 'revision': boot['revision']})
            self.assertEqual(rejected.exception.status_code, 409)
            self.assertEqual(rejected.exception.detail['code'], 'layout_conflict')
            self.assertEqual((await bootstrap(self.state))['revision'], boot['revision'])
        async with lifespan(self.app):
            restarted = await bootstrap(self.state)
            self.assertEqual(restarted['panes'][0]['title'], 'Alpha')
            self.assertEqual(restarted['settings']['workspaces'][0]['name'], 'Operator edit')
        self.assertEqual([path.read_bytes() for path in (self.layout, catalog)], [layout_bytes, catalog_bytes])
        self.assertEqual([path.stat().st_mtime_ns for path in (self.layout, catalog)], timestamps)

    async def test_workspace_layout_options_persist_independently(self):
        async with lifespan(self.app):
            boot = await bootstrap(self.state)
            settings = boot['settings']
            workers, notes = settings['workspaces']
            canonical = workers['layout'].copy()
            workers.update(layoutStyle='columns', minColumnWidthPx=405, minRowHeightPx=255)
            notes['layoutStyle'] = 'rows'
            draft = await put_settings(self.state, {'settings': settings, 'revision': boot['revision']})
            self.assertEqual(draft['settings']['workspaces'], [workers, notes])
            self.assertNotIn('layoutStyle', self.persisted().raw['workspaces'][0])
            with self.assertRaises(HTTPException) as stale:
                await put_settings(self.state, {'settings': settings, 'revision': boot['revision']})
            self.assertEqual(stale.exception.detail['code'], 'layout_conflict')

            workers['layoutStyle'] = 'auto-retile'
            del workers['minColumnWidthPx']
            reset = await put_settings(self.state, {'settings': settings, 'revision': draft['revision']})
            reset_worker = reset['settings']['workspaces'][0]
            self.assertEqual(reset_worker['layout'], canonical)
            self.assertEqual(reset_worker['minRowHeightPx'], 255)
            self.assertNotIn('layoutStyle', reset_worker)
            self.assertNotIn('minColumnWidthPx', reset_worker)
        async with lifespan(self.app):
            self.assertEqual((await bootstrap(self.state))['settings']['workspaces'], reset['settings']['workspaces'])
            self.assertNotIn('layoutStyle', self.persisted().workspaces[1])

    async def test_invalid_workspace_layout_options_do_not_change_the_revision(self):
        async with lifespan(self.app):
            boot = await bootstrap(self.state)
            settings = boot['settings']
            workspace = settings['workspaces'][0]
            for key, value in [('layoutStyle', 'grid'), ('minColumnWidthPx', True), ('minRowHeightPx', 1.5)]:
                with self.subTest(key=key), self.assertRaises(HTTPException) as invalid:
                    await put_settings(self.state, {'settings': settings | {
                        'workspaces': [workspace | {key: value}, settings['workspaces'][1]],
                    }, 'revision': boot['revision']})
                self.assertEqual(invalid.exception.status_code, 400)
                self.assertIn(key, invalid.exception.detail)
            self.assertEqual((await bootstrap(self.state))['revision'], boot['revision'])

    async def test_closing_a_workspace_preserves_ownership_of_its_running_pane(self):
        async with lifespan(self.app):
            boot = await bootstrap(self.state)
            pane = self.state.panes['Alpha']
            process = Mock()
            process.isalive.return_value = True
            pane.process = process
            pane.lifecycle.running()
            try:
                notes = boot['settings']['workspaces'][-1]
                updated = boot['settings'] | {'workspaces': [notes], 'activeWorkspaceId': notes['id']}
                await put_settings(self.state, {'settings': updated, 'revision': boot['revision']})
                self.assertIs(self.state.panes['Alpha'], pane)
                self.assertEqual((await bootstrap(self.state))['panes'], [])
                self.assertEqual([pane['title'] for pane in self.persisted().panes], ['Alpha', 'Beta'])
                with self.assertRaises(HTTPException) as error:
                    await pane_action(self.state, 'Alpha', 'restart')
                self.assertEqual(error.exception.status_code, 404)
            finally:
                pane.process = None
            await bootstrap(self.state)
            self.assertNotIn('Alpha', self.state.panes)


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

    def test_profile_restores_positions_names_and_duplicate_nicknames(self):
        layout = write_layout(self.root, [
            {'workspace': 'First', 'panes': [{'template': 'terminal', 'name': 'Alpha'}]},
            {'workspace': 'Second', 'panes': [{'template': 'terminal', 'name': 'Beta'}]},
        ])
        original = layout.read_bytes()
        runtime = LayoutRuntime(layout, self.root)
        stale = LayoutRuntime(layout, self.root)
        first, second = runtime.settings()['workspaces']
        first['name'] = 'Planning'
        first['layout'], second['layout'] = second['layout'], first['layout']
        labels = {'Alpha': 'Build', 'Beta': 'Build'}
        self.save(runtime, workspaces=[second, first], paneNicknames=labels)
        with self.assertRaises(LayoutConflict):
            self.save(stale, fontSize=20)
        restored = LayoutRuntime(layout, self.root)
        self.assertEqual(restored.settings(), runtime.settings())
        self.assertEqual(restored.settings()['paneNicknames'], labels)
        self.assertEqual(restored.config.workspaces[1]['name'], 'Planning')
        self.assertEqual(restored.config.panes[0]['title'], 'Alpha')
        self.assertEqual(layout.read_bytes(), original)
        self.save(restored, paneNicknames={})
        self.assertFalse(LayoutRuntime(layout, self.root).settings().get('paneNicknames'))

    def test_invalid_personal_file_is_reported_and_preserved(self):
        invalid = b'{broken config'
        self.layouts.mkdir()
        self.personal.write_bytes(invalid)
        self.assertEqual(select_layout(self.root), self.personal)
        with self.assertRaises(LayoutConfigError) as error:
            LayoutRuntime(select_layout(self.root), self.root)
        self.assertEqual(error.exception.path, self.personal)
        self.assertEqual(self.personal.read_bytes(), invalid)

    def test_shipped_default_stays_byte_identical_after_settings_and_navigation(self):
        self.shipped.write_text(json.dumps({'workspaces': [
            {'workspace': 'First', 'panes': []}, {'workspace': 'Second', 'panes': []},
        ]}), encoding='utf-8')
        runtime = LayoutRuntime(select_layout(self.root), self.root)
        selected = runtime.config.workspaces[1]['id']
        original = (self.shipped.read_bytes(), self.shipped.stat().st_mtime_ns)

        self.save(runtime, activeWorkspaceId=selected, fontSize=18)
        self.assertEqual(runtime.settings()['fontSize'], 18)
        restarted = LayoutRuntime(select_layout(self.root), self.root)
        self.assertEqual(restarted.settings()['activeWorkspaceId'], selected)
        self.assertEqual(restarted.settings()['fontSize'], 18)
        self.assertEqual(restarted.path, self.shipped)
        self.assertFalse(self.personal.exists())
        self.assertEqual((self.shipped.read_bytes(), self.shipped.stat().st_mtime_ns), original)

    def test_preferences_only_restart_and_reset(self):
        layout = write_layout(self.root, [{'workspace': 'First', 'panes': []}])
        runtime = LayoutRuntime(layout, self.root)
        original = layout.read_bytes()
        for mode in ('steer', 'queue'):
            values = {
                'managedTurnAction': mode, 'showEmergencyStop': False, 'suitePreferences': {'volume': '37'},
                'cursorBlink': False, 'theme': 'dark', 'terminalPalette': 'light', 'fontSize': 19,
                'fontFamily': 'monospace', 'cursorStyle': 'bar', 'scrollback': 9000,
                'copyOnSelection': True, 'confirmExit': False, 'multilinePasteGuard': True,
                'rightClick': 'paste', 'attentionAlert': 'bell',
            }
            self.save(runtime, **values)
            runtime = LayoutRuntime(layout, self.root)
            for key, value in values.items():
                self.assertEqual(runtime.settings()[key], value)
        self.assertEqual(layout.read_bytes(), original)

    def test_layout_edit_preserves_preferences_only(self):
        layout = write_layout(self.root, [
            {'workspace': 'Workers', 'panes': [{'template': 'terminal', 'name': 'Alpha'}]},
            {'workspace': 'Notes', 'panes': []},
        ])
        for mode in ('steer', 'queue'):
            runtime = LayoutRuntime(layout, self.root)
            first, second = runtime.settings()['workspaces']
            self.save(runtime, managedTurnAction=mode, fontSize=19, activeWorkspaceId=second['id'],
                      workspaces=[first | {'maximized': 'Alpha'}, second])
            with layout.open('a', encoding='utf-8') as stream:
                stream.write('\n')
            restored = LayoutRuntime(layout, self.root).settings()
            self.assertEqual(restored['managedTurnAction'], mode)
            self.assertEqual(restored['fontSize'], 19)
            self.assertEqual(restored['activeWorkspaceId'], first['id'])
            self.assertIsNone(restored['workspaces'][0]['maximized'])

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

        self.save(runtime, activeWorkspaceId=first['id'], workspaces=[first, second])
        restarted = LayoutRuntime(layout, self.root)
        self.assertEqual(restarted.settings()['activeWorkspaceId'], first['id'])
        self.assertEqual(restarted.settings()['workspaces'][0]['maximized'], 'Alpha')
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
        self.save(runtime, activeWorkspaceId=selected, managedTurnAction='steer')
        other_root = self.root / 'other'
        other_root.mkdir()
        other = LayoutRuntime(write_layout(other_root, workspaces, profile='two'), self.root)
        self.assertNotEqual(runtime.session_path.parent, other.session_path.parent)
        self.assertEqual(other.settings()['activeWorkspaceId'], startup)
        self.assertNotEqual(other.settings().get('managedTurnAction'), 'steer')
        revision = layout.read_bytes() + b'\n// Operator layout revision\n'
        layout.write_bytes(revision)
        self.assertEqual(LayoutRuntime(layout, self.root).settings()['activeWorkspaceId'], startup)
        self.assertEqual(layout.read_bytes(), revision)
