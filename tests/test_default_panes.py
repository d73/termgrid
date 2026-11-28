import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from fastapi import HTTPException

from backend import service
from backend.bridge import read_frame, write_frame
from backend.default_panes import ensure_default_panes, make_default_panes, portable_default_panes

if __package__:
    from ._test_paths import TEMP
else:
    from _test_paths import TEMP



class DefaultPaneTests(unittest.TestCase):
    def test_create_agent_saves_unique_valid_definition(self):
        import asyncio
        from fastapi import HTTPException
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            old_data, old_root, old_panes = service.DATA, service.ROOT, service.PANES
            service.DATA = service.ROOT = Path(tmp)
            service.PANES = {}
            try:
                (service.DATA / 'panes.json').write_text('[]', encoding='utf-8')
                with patch.dict('os.environ', {'TERMGRID_AGENTCHATTR_DIR': tmp}):
                    result = asyncio.run(service.create_agent_pane({'role': 'codex', 'name': 't-c3'}))
                self.assertEqual(result['pane']['id'], 'agent-t-c3')
                saved = json.loads((service.DATA / 'panes.json').read_text(encoding='utf-8'))
                self.assertEqual(saved[0]['command'][saved[0]['command'].index('--name') + 1], 't-c3')
                self.assertEqual(saved[0]['role'], 'codex')
                self.assertIn('agent-t-c3', service.PANES)
                for request, expected in (({'role': 'codex', 'name': 't-c3'}, 409), ({'role': 'codex', 'name': '../bad'}, 400), ({'role': 'shell', 'name': 'abc'}, 400)):
                    with self.assertRaises(HTTPException) as raised:
                        asyncio.run(service.create_agent_pane(request))
                    self.assertEqual(raised.exception.status_code, expected)
                self.assertEqual(json.loads((service.DATA / 'panes.json').read_text(encoding='utf-8')), saved)
            finally:
                service.DATA, service.ROOT, service.PANES = old_data, old_root, old_panes

    def test_default_definitions_use_wrappers_and_are_created_once(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            root = Path(tmp) / "termgrid"
            root.mkdir()
            agent = Path(tmp) / "agentchattr"
            env = {
                "TERMGRID_AGENTCHATTR_DIR": str(agent),
                "USERPROFILE": tmp,
                "LOCALAPPDATA": str(Path(tmp) / "AppData"),
                "COMSPEC": r"C:\Windows\System32\cmd.exe",
            }
            panes = make_default_panes(root, env)
            self.assertEqual([p["id"] for p in panes], ["cmd", "claude", "agy", "codex-1", "codex-2"])
            self.assertTrue(all(p["autoStart"] for p in panes))
            self.assertTrue(all(p["ptyBridge"] for p in panes[1:]))
            self.assertEqual(panes[1]["command"][1], str((agent / "wrapper.py").resolve()))
            self.assertEqual(panes[3]["command"][-3:], ["--", "--no-daemon", "--approve-for-me"])
            expected = ["claude", "agy", "c1", "c2"]
            for defaults in (panes, portable_default_panes()):
                self.assertEqual([p["command"][p["command"].index("--name") + 1] for p in defaults[1:]], expected)
                for pane in defaults[1:]:
                    command = pane["command"]
                    if "--" in command:
                        self.assertLess(command.index("--name"), command.index("--"))
            destination = root / "data" / "panes.json"
            self.assertTrue(ensure_default_panes(destination, root, env))
            self.assertEqual(json.loads(destination.read_text(encoding="utf-8")), [])
            destination.write_text('[{"custom": true}]', encoding="utf-8")
            self.assertFalse(ensure_default_panes(destination, root, env))
            self.assertEqual(destination.read_text(encoding="utf-8"), '[{"custom": true}]')

    def test_generic_profile_initializes_empty_and_preserves_existing(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            root = Path(tmp) / "termgrid"
            root.mkdir()
            path = root / "panes.json"
            env = {"TERMGRID_PROFILE": "generic", "COMSPEC": "cmd.exe"}
            self.assertTrue(ensure_default_panes(path, root, env))
            panes = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(panes, [])
            portable_path = root / "portable.json"
            self.assertTrue(ensure_default_panes(portable_path, root, env, portable=True))
            portable = json.loads(portable_path.read_text(encoding="utf-8"))
            self.assertEqual(portable, [])
            path.write_text('[{"custom": true}]', encoding="utf-8")
            self.assertFalse(ensure_default_panes(path, root, env))
            self.assertEqual(path.read_text(encoding="utf-8"), '[{"custom": true}]')

    def test_invalid_autostart_and_reserved_environment_rejected(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            old = service.DATA
            service.DATA = Path(tmp)
            self.addCleanup(setattr, service, "DATA", old)
            base = {"id": "x", "title": "X", "role": "cmd", "command": ["cmd"], "cwd": tmp}
            for extra in (
                {"autoStart": "yes"},
                {"env": {"TERMGRID_BRIDGE_TOKEN": "override"}},
            ):
                (service.DATA / "panes.json").write_text(json.dumps([base | extra]), encoding="utf-8")
                with self.assertRaises(ValueError):
                    service.load_panes()

    def test_concurrent_creation_preserves_the_winner(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            destination = Path(tmp) / "panes.json"

            def competing_rename(source, target):
                destination.write_text("existing", encoding="utf-8")
                raise FileExistsError(target)

            with patch("backend.default_panes.os.rename", side_effect=competing_rename):
                self.assertFalse(ensure_default_panes(destination, tmp))
            self.assertEqual(destination.read_text(encoding="utf-8"), "existing")
            self.assertEqual(list(Path(tmp).iterdir()), [destination])

    def test_inject_delay_validation(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp, patch.object(service, "DATA", Path(tmp)):
            base = {"id": "x", "title": "X", "role": "cmd", "command": ["cmd"], "cwd": tmp}
            for delay in (0.5, 1.25, 10):
                (service.DATA / "panes.json").write_text(json.dumps([base | {"injectDelay": delay}]))
                self.assertEqual(service.load_panes()[0]["injectDelay"], delay)
            for delay in (True, None, "2", 0.49, 10.01, float("nan"), float("inf")):
                (service.DATA / "panes.json").write_text(json.dumps([base | {"injectDelay": delay}]))
                with self.subTest(delay=delay), self.assertRaises(ValueError):
                    service.load_panes()


class PaneShutdownTests(unittest.IsolatedAsyncioTestCase):
    async def test_restart_lets_wrapper_exit_before_closing_bridge(self):
        pane = service.Pane({"id": "codex", "title": "Codex", "role": "codex"}, asyncio.get_running_loop())
        pane.status = "running"
        pane.process = Mock(exitstatus=0)
        pane.process.isalive.return_value = True
        bridge = pane.bridge = service.PaneBridge(pane)
        pane.bridge_env = await bridge.start()
        reader, writer = await asyncio.open_connection("127.0.0.1", int(pane.bridge_env["TERMGRID_BRIDGE_PORT"]))
        try:
            await write_frame(writer, {"type": "hello", "token": bridge.token})
            self.assertEqual(await read_frame(reader), {"type": "ready"})
            await write_frame(writer, {"type": "wait_shutdown"})
            with (
                patch.object(service, "PANES", {"codex": pane}),
                patch.object(service, "prune_deleted_panes"),
                patch.object(service, "start_pane", new_callable=AsyncMock) as start,
            ):
                restart = asyncio.create_task(service.pane_action("codex", "restart"))
                try:
                    self.assertEqual(await asyncio.wait_for(read_frame(reader), 1), {"type": "shutdown"})
                    self.assertIs(pane.bridge, bridge)
                    start.assert_not_awaited()
                    with self.assertRaises(HTTPException) as error:
                        await service.pane_action("codex", "stop")
                    self.assertEqual(error.exception.status_code, 409)
                    pane.process.isalive.return_value = False
                    pane._exited(pane.process)
                    await asyncio.wait_for(restart, 1)
                finally:
                    if not restart.done():
                        restart.cancel()
                        await asyncio.gather(restart, return_exceptions=True)
            pane.process.sendintr.assert_not_called()
            start.assert_awaited_once_with(pane)
            self.assertIsNone(pane.bridge)
        finally:
            writer.close()
            await writer.wait_closed()
            await bridge.close()

    async def test_stop_falls_back_when_wrapper_stays_alive(self):
        pane = service.Pane({"id": "codex", "title": "Codex", "role": "codex"}, asyncio.get_running_loop())
        pane.status = "running"
        pane.process = Mock()
        pane.process.isalive.return_value = True
        bridge = pane.bridge = service.PaneBridge(pane)
        with (
            patch.object(service, "PANES", {"codex": pane}),
            patch.object(pane, "stop") as stop,
            patch.object(service.asyncio, "sleep", new_callable=AsyncMock) as sleep,
        ):
            await service.pane_action("codex", "stop")
        self.assertTrue(bridge.shutdown.is_set())
        self.assertEqual(sleep.await_count, 20)
        stop.assert_called_once_with(grace=3)
        self.assertIsNone(pane.bridge)


class AutoStartTests(unittest.IsolatedAsyncioTestCase):
    async def test_configured_codex_registers_before_saved_worker_starts(self):
        config = Path(__file__).resolve().parents[1] / 'ai.json'
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            data = Path(tmp)
            (data / 'panes.json').write_text(json.dumps([
                {'id': 'c1', 'title': 'c1', 'role': 'codex', 'command': ['python.exe'], 'cwd': str(data)},
                {'id': 'custom', 'title': 'Custom', 'role': 'custom', 'command': ['cmd.exe'], 'cwd': str(data)},
            ]), encoding='utf-8')
            primary_started, worker_started = asyncio.Event(), asyncio.Event()
            started = []

            async def start(pane):
                pane_id = pane.definition['id']
                started.append(pane_id)
                if pane_id == 'codex':
                    pane.bridge = service.PaneBridge(pane)
                    primary_started.set()
                elif pane_id == 'c1':
                    worker_started.set()

            with (
                patch.object(service, 'DATA', data),
                patch.object(service, 'PANES', {}),
                patch.object(service, 'settings_load'),
                patch.object(service, 'presence_watch', new_callable=AsyncMock),
                patch.object(service, 'start_pane', side_effect=start),
                patch('backend.service.asyncio.sleep', new_callable=AsyncMock),
                patch.dict('os.environ', {'TERMGRID_PROFILE': 'ai', 'TERMGRID_INSTANCE_CONFIG': str(config)}),
            ):
                async with service.lifespan(service.app):
                    await asyncio.wait_for(primary_started.wait(), 2)
                    self.assertEqual(list(service.PANES)[:2], ['c1', 'custom'])
                    self.assertNotIn('c1', started)
                    service.PANES['codex'].bridge.startup_finished.set()
                    await asyncio.wait_for(worker_started.wait(), 2)
                    self.assertLess(started.index('codex'), started.index('c1'))

    async def test_saved_support_service_flag_does_not_launch_helpers(self):
        definition = {
            "id": "cmd",
            "role": "shell",
            "command": ["cmd.exe"],
            "startSupportServices": True,
        }
        pane = service.Pane(definition, asyncio.get_running_loop())
        with (
            patch.object(pane, "start") as start,
            patch.object(asyncio, "to_thread", new_callable=AsyncMock) as run_in_thread,
        ):
            await service.start_pane(pane)
            await asyncio.sleep(0)
        start.assert_not_called()
        run_in_thread.assert_awaited_once_with(start, input_gate_held=True)

    async def test_lifespan_yields_before_autostart_and_cancels_it_on_shutdown(self):
        entered = asyncio.Event()
        cancelled = asyncio.Event()
        async def slow_start(panes):
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
        with (patch.object(service, 'settings_load'), patch.object(service, 'ensure_default_panes'),
              patch.object(service, 'load_panes', return_value=[]),
              patch.object(service, 'start_automatic', side_effect=slow_start),
              patch.dict('os.environ', {'TERMGRID_PROFILE': 'generic'})):
            async with service.lifespan(service.app):
                await asyncio.wait_for(entered.wait(), 1)
                self.assertFalse(cancelled.is_set())
            self.assertTrue(cancelled.is_set())

    async def test_failed_pane_does_not_prevent_later_panes_from_starting(self):
        panes = [SimpleNamespace(definition={'id': name, 'autoStart': True}, status='starting') for name in ('first', 'second')]
        async def start(pane):
            if pane.definition['id'] == 'first':
                raise RuntimeError('failed')
            pane.status = 'running'
        with patch.object(service, 'start_pane', side_effect=start), patch('backend.service.asyncio.sleep', new_callable=AsyncMock):
            await service.start_automatic(panes)
        self.assertEqual([pane.status for pane in panes], ['failed', 'running'])

    async def test_only_true_starts_in_order(self):
        panes = [
            SimpleNamespace(definition={"id": "first", "autoStart": True}),
            SimpleNamespace(definition={"id": "disabled", "autoStart": False}),
            SimpleNamespace(definition={"id": "last", "autoStart": True}),
        ]
        with (
            patch.object(service, "start_pane", new_callable=AsyncMock) as start,
            patch("backend.service.asyncio.sleep", new_callable=AsyncMock),
        ):
            await service.start_automatic(panes)
        self.assertEqual([call.args[0].definition["id"] for call in start.await_args_list], ["first", "last"])

    async def test_previously_saved_admin_auto_start_requires_manual_start(self):
        definition = {"id": "admin", "title": "Admin", "role": "shell", "shellType": "cmd",
                      "cwd": ".", "command": ["cmd.exe"], "autoStart": True, "elevated": True}
        with (patch.object(service, "settings_load"), patch.object(service, "ensure_default_panes"),
              patch.object(service, "load_panes", return_value=[definition]),
              patch.object(service, "start_pane", new_callable=AsyncMock) as start,
              patch.dict("os.environ", {"TERMGRID_INSTANCE_CONFIG": ""})):
            async with service.lifespan(service.app):
                await asyncio.sleep(0)
                pane = service.PANES["admin"]
                self.assertEqual(pane.status, "stopped")
                self.assertFalse(pane.snapshot()["shellConfig"]["autoStart"])
                start.assert_not_awaited()
                await service.pane_action("admin", "start")
                start.assert_awaited_once_with(pane)
