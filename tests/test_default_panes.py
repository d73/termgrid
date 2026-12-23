import asyncio
import threading
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from fastapi import HTTPException

from backend import app_factory, service
from backend import pane_autostart as startup
from backend.api import pane_routes
from backend.api.pane_routes import pane_action
from backend.pane_autostart import start_automatic
from backend.app_factory import lifespan
from backend.app_state import AppState
from backend.bridge import PaneBridge, read_frame, write_frame
from backend.panes import Pane, wait_for_process_exit
from tests._test_paths import TEMP
from tests.layout_fixture import write_pane_layout


class PaneShutdownTests(unittest.IsolatedAsyncioTestCase):
    async def test_bridge_closes_and_reader_joins_overlap(self):
        bridges = asyncio.Barrier(2)
        readers = threading.Barrier(2, timeout=1)
        panes = [Mock(process=None) for _ in range(2)]
        for pane in panes:
            pane.bridge.close = AsyncMock(side_effect=bridges.wait)
            pane.reader.join.side_effect = lambda timeout: readers.wait()
        await asyncio.wait_for(app_factory.finish_shutdown(panes), 2)
        for pane in panes:
            pane.stop.assert_called_once_with(grace=2)
            pane.detach_bridge.assert_called_once()
            pane.reader.join.assert_called_once()

    async def test_restart_lets_client_exit_before_closing_bridge(self):
        pane = Pane({"id": "coordinator", "title": "Coordinator", "role": "custom"}, asyncio.get_running_loop())
        pane.lifecycle.running()
        pane.process = Mock(exitstatus=0)
        pane.process.isalive.return_value = True
        bridge = pane.bridge = PaneBridge(pane)
        pane.bridge_env = await bridge.start()
        reader, writer = await asyncio.open_connection("127.0.0.1", int(pane.bridge_env["TERMGRID_BRIDGE_PORT"]))
        try:
            await write_frame(writer, {"type": "hello", "token": bridge.token})
            self.assertEqual(await read_frame(reader), {"type": "ready"})
            await write_frame(writer, {"type": "wait_shutdown"})
            state = AppState(panes={"coordinator": pane})
            state.lifecycle.started()
            with (
                patch.object(pane_routes, "countdown"),
                patch.object(startup, "start_pane", new_callable=AsyncMock) as start,
                patch.object(pane_routes, "wait_for_process_exit", wraps=wait_for_process_exit) as wait,
            ):
                restart = asyncio.create_task(pane_action(state, "coordinator", "restart"))
                try:
                    self.assertEqual(await asyncio.wait_for(read_frame(reader), 1), {"type": "shutdown"})
                    self.assertIs(pane.bridge, bridge)
                    start.assert_not_awaited()
                    with self.assertRaises(HTTPException) as error:
                        await pane_action(state, "coordinator", "stop")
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
            wait.assert_awaited_once_with(pane.process, 6)
            self.assertIsNone(pane.bridge)
        finally:
            writer.close()
            await writer.wait_closed()
            await bridge.close()

    async def test_stop_falls_back_when_client_stays_alive(self):
        pane = Pane({"id": "coordinator", "title": "Coordinator", "role": "custom"}, asyncio.get_running_loop())
        pane.lifecycle.running()
        pane.process = Mock()
        pane.process.isalive.return_value = True
        bridge = pane.bridge = PaneBridge(pane)
        state = AppState(panes={"coordinator": pane})
        with (
            patch.object(pane, "stop") as stop,
            patch("backend.panes.wait_for_process_exit", new_callable=AsyncMock) as wait,
        ):
            await pane_action(state, "coordinator", "stop")
        self.assertTrue(bridge.shutdown.is_set())
        wait.assert_awaited_once_with(pane.process, 2)
        stop.assert_called_once_with(grace=3)
        self.assertIsNone(pane.bridge)

    async def test_stop_without_bridge_keeps_full_interrupt_grace(self):
        pane = Pane({"id": "coordinator", "title": "Coordinator", "role": "custom"}, asyncio.get_running_loop())
        pane.lifecycle.running()
        pane.process = Mock()
        state = AppState(panes={"coordinator": pane})
        with (patch.object(pane, "stop") as stop,
              patch("backend.panes.wait_for_process_exit", new_callable=AsyncMock) as wait):
            await pane_action(state, "coordinator", "stop")
        wait.assert_not_awaited()
        stop.assert_called_once_with(grace=5)


class AutoStartTests(unittest.IsolatedAsyncioTestCase):
    async def test_independent_launches_use_three_slots(self):
        panes = [Pane({"id": str(i), "autoStart": True}, asyncio.get_running_loop()) for i in range(7)]
        release = asyncio.Event()
        full = asyncio.Event()
        started = []

        async def start(pane):
            started.append(pane)
            if len(started) == 3:
                full.set()
            await release.wait()

        with patch.object(startup, "start_pane", side_effect=start):
            task = asyncio.create_task(start_automatic(panes))
            try:
                await asyncio.wait_for(full.wait(), 1)
                self.assertEqual(started, panes[:3])
            finally:
                release.set()
                await asyncio.wait_for(task, 1)
        self.assertEqual(started, panes)

    async def test_declared_bridge_dependency_waits_before_starting_followers(self):
        loop = asyncio.get_running_loop()
        panes = [
            Pane({"id": "worker", "autoStart": True, "readyAfter": ["primary"]}, loop),
            Pane({"id": "primary", "autoStart": True}, loop),
            Pane({"id": "follower", "autoStart": True, "readyAfter": ["primary"]}, loop),
        ]
        primary_started = asyncio.Event()
        started = []

        async def start(pane):
            pane_id = pane.definition["id"]
            started.append(pane_id)
            if pane_id == "primary":
                pane.bridge = PaneBridge(pane)
                primary_started.set()

        with (patch.object(startup, "start_pane", side_effect=start),
              patch.object(asyncio, "sleep", new_callable=AsyncMock)):
            task = asyncio.create_task(start_automatic(panes))
            try:
                await asyncio.wait_for(primary_started.wait(), 2)
                self.assertEqual(started, ["primary"])
                panes[1].bridge.startup_finished.set()
                await asyncio.wait_for(task, 2)
                self.assertEqual(started, ["primary", "worker", "follower"])
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

    async def test_lifespan_yields_before_autostart_and_cancels_it_on_shutdown(self):
        entered = asyncio.Event()
        cancelled = asyncio.Event()
        async def slow_start(panes):
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            config = write_pane_layout(Path(directory))
            with (patch.object(app_factory, 'start_automatic', side_effect=slow_start),
                  patch.dict('os.environ', {'TERMGRID_INSTANCE_CONFIG': str(config)})):
                async with lifespan(service.create_app()):
                    await asyncio.wait_for(entered.wait(), 1)
                    self.assertFalse(cancelled.is_set())
        self.assertTrue(cancelled.is_set())

    async def test_failed_pane_does_not_prevent_later_panes_from_starting(self):
        panes = [Pane({"id": name, "autoStart": True}, asyncio.get_running_loop()) for name in ("first", "second")]
        for pane in panes:
            pane.lifecycle.starting()

        async def start(pane):
            if pane.definition['id'] == 'first':
                raise RuntimeError('failed')
            pane.lifecycle.running()
        with patch.object(startup, 'start_pane', side_effect=start), patch('asyncio.sleep', new_callable=AsyncMock):
            await start_automatic(panes)
        self.assertEqual([pane.status for pane in panes], ['failed', 'running'])

    async def test_only_true_starts_in_order(self):
        panes = [
            Pane({"id": "first", "autoStart": True}, asyncio.get_running_loop()),
            Pane({"id": "disabled", "autoStart": False}, asyncio.get_running_loop()),
            Pane({"id": "last", "autoStart": True}, asyncio.get_running_loop()),
        ]
        with (
            patch.object(startup, "start_pane", new_callable=AsyncMock) as start,
            patch("asyncio.sleep", new_callable=AsyncMock),
        ):
            await start_automatic(panes)
        self.assertEqual([call.args[0].definition["id"] for call in start.await_args_list], ["first", "last"])

    async def test_elevated_pane_never_starts_automatically(self):
        definition = {"id": "admin", "title": "Admin", "role": "shell", "shellType": "cmd",
                      "cwd": ".", "command": ["cmd.exe"], "autoStart": True, "elevated": True}
        pane = Pane(definition, asyncio.get_running_loop())
        with patch.object(startup, "start_pane", new_callable=AsyncMock) as start:
            await start_automatic([pane])
            self.assertEqual(pane.status, "stopped")
            self.assertFalse(pane.snapshot()["shellConfig"]["autoStart"])
            start.assert_not_awaited()
