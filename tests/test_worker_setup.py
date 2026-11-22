import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from termgrid.worker_setup import configure_workers
from termgrid.default_panes import make_default_panes


class WorkerSetupTests(unittest.TestCase):
    def test_fresh_ai_data_creates_orchestrators_and_workers(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'panes.json').write_text(json.dumps(make_default_panes(root)))
            configure_workers(root)
            settings = json.loads((root / 'settings.json').read_text())
            panes = json.loads((root / 'panes.json').read_text())
            self.assertEqual([s['name'] for s in settings['workspaces']], ['Orchestrators', 'Codex Workers 1', 'Codex Workers 2'])
            self.assertEqual([len(s['layout']) for s in settings['workspaces']], [2, 4, 4])
            self.assertEqual(sum(p['role'] == 'codex' and p['autoStart'] for p in panes), 8)

    def test_existing_workers_reused_and_setup_runs_once(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            panes = [{'id': 'claude', 'role': 'claude'}, {'id': 'agy', 'role': 'antigravity'}]
            panes += [{'id': f'codex-{n}', 'role': 'codex', 'title': f'Codex {n}', 'command': ['python', 'wrapper.py', 'codex', '--name', f't-c{n}', '--', '--no-daemon'], 'cwd': directory, 'autoStart': True} for n in range(1, 4)]
            settings = {'version': 1, 'workspaces': [{'id': 'orchestrators', 'name': 'Orchestrators', 'layout': {'claude': {'x': 0}, 'agy': {'x': 6}}}, {'id': 'workers', 'name': 'Codex Workers', 'layout': {p['id']: {} for p in panes[2:]}}], 'activeWorkspaceId': 'workers'}
            (root / 'panes.json').write_text(json.dumps(panes))
            (root / 'settings.json').write_text(json.dumps(settings))
            configure_workers(root)
            result = json.loads((root / 'settings.json').read_text())
            saved = json.loads((root / 'panes.json').read_text())
            self.assertEqual(result['workspaces'][0], settings['workspaces'][0])
            self.assertEqual([w['name'] for w in result['workspaces']], ['Orchestrators', 'Codex Workers 1', 'Codex Workers 2'])
            self.assertEqual(result['activeWorkspaceId'], 'workers')
            self.assertEqual(len(saved), 10)
            self.assertEqual(list(result['workspaces'][1]['layout'])[:3], ['codex-1', 'codex-2', 'codex-3'])
            self.assertEqual([len(w['layout']) for w in result['workspaces'][1:]], [4, 4])
            self.assertEqual({tuple(rect.values()) for rect in result['workspaces'][1]['layout'].values()}, {(0, 0, 6, 6), (6, 0, 6, 6), (0, 6, 6, 6), (6, 6, 6, 6)})
            before = (root / 'settings.json').read_bytes(), (root / 'panes.json').read_bytes()
            configure_workers(root)
            self.assertEqual(before, ((root / 'settings.json').read_bytes(), (root / 'panes.json').read_bytes()))

    def test_conflicting_workspace_fails_without_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'panes.json').write_text(json.dumps([{'id': 'shell', 'role': 'launcher'}]))
            (root / 'settings.json').write_text(json.dumps({'workspaces': [{'name': 'Codex Workers', 'layout': {'shell': {}}}]}))
            before = (root / 'settings.json').read_bytes(), (root / 'panes.json').read_bytes()
            with self.assertRaises(ValueError):
                configure_workers(root)
            self.assertEqual(before, ((root / 'settings.json').read_bytes(), (root / 'panes.json').read_bytes()))


class WorkerStartupTests(unittest.IsolatedAsyncioTestCase):
    async def test_conflicting_layout_starts_without_changing_files(self):
        from termgrid import service

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'panes.json').write_text(json.dumps([{'id': 'shell', 'role': 'launcher'}]))
            (root / 'settings.json').write_text(json.dumps({'workspaces': [{'name': 'Codex Workers', 'layout': {'shell': {}}}]}))
            before = (root / 'settings.json').read_bytes(), (root / 'panes.json').read_bytes()
            with patch.object(service, 'DATA', root), patch.dict('os.environ', {'TERMGRID_PROFILE': 'ai', 'TERMGRID_CODEX_WORKERS': '8'}), patch.object(service, 'load_panes', return_value=[]), patch.object(service, 'start_automatic', new_callable=AsyncMock), self.assertLogs(service.__name__, level='ERROR'):
                async with service.lifespan(service.app):
                    self.assertEqual(before, ((root / 'settings.json').read_bytes(), (root / 'panes.json').read_bytes()))


if __name__ == '__main__':
    unittest.main()
