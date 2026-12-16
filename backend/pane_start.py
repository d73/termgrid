"""Serialize pane startup with terminal input and roll back canceled launches."""

import asyncio
from contextlib import suppress
from pathlib import Path

from backend.bridge import PaneBridge
from backend.panes import PaneError, enqueue_client, process_running


async def close_pane_bridge(pane):
    if pane.bridge is not None:
        await pane.bridge.close()
        pane.bridge = None
        pane.bridge_env = {}


async def _rollback_start(pane):
    try:
        pane.stop()
    finally:
        await close_pane_bridge(pane)


async def cleanup_completed_start(pane, process, bridge):
    """Cancellation can arrive after the gate was released and a replacement started."""
    async with pane.input_gate:
        if pane.process is process and pane.bridge is bridge:
            await _rollback_start(pane)


def _validate_start(pane):
    cwd = pane.definition.get("cwd")
    if cwd is not None and not Path(cwd).is_dir():
        raise PaneError(f"Working directory does not exist: {Path(cwd).resolve()}")
    if process_running(pane.process):
        raise PaneError("pane is still running or stopping")
    executable = Path(pane.definition["command"][0])
    if executable.is_absolute() and not executable.is_file():
        raise PaneError(f"Executable does not exist: {executable}")


async def _launch_locked(pane, cancelled):
    """Keep the gate until the start thread and any rollback have finished."""
    started = None
    try:
        await close_pane_bridge(pane)
        pane.screen = None
        if pane.definition.get("ptyBridge") is True:
            pane.bridge = PaneBridge(pane)
            pane.bridge_env = await pane.bridge.start()
        if cancelled.is_set():
            return None
        await asyncio.to_thread(pane.start, input_gate_held=True)
        if pane.status == "running":
            for queue in tuple(pane.clients):
                enqueue_client(pane.clients, queue, ("started", None))
        started = pane.process, pane.bridge
        return started
    finally:
        if cancelled.is_set():
            await _rollback_start(pane)
        elif started is None:
            await close_pane_bridge(pane)


async def _start_worker(pane, cancelled):
    try:
        await asyncio.wait_for(pane.input_gate.acquire(), 1)
    except TimeoutError as exc:
        raise PaneError("pane input is still in progress") from exc
    try:
        if cancelled.is_set():
            return None
        if process_running(pane.process):
            raise PaneError("pane is still running or stopping")
        return await _launch_locked(pane, cancelled)
    finally:
        pane.input_gate.release()


def _protected_task(coroutine):
    # A second cancellation can detach the caller before it observes the result.
    task = asyncio.create_task(coroutine)
    task.add_done_callback(lambda done: None if done.cancelled() else done.exception())
    return task


async def start_pane(pane):
    """Start one pane without letting caller cancellation orphan its process."""
    _validate_start(pane)
    cancelled = asyncio.Event()
    worker = _protected_task(_start_worker(pane, cancelled))
    try:
        await asyncio.shield(worker)
    except asyncio.CancelledError:
        cancelled.set()
        if not worker.done():
            # The worker owns rollback while it holds the input gate.
            with suppress(Exception):
                await asyncio.shield(worker)
        elif not worker.cancelled() and worker.exception() is None:
            started = worker.result()
            if started is not None:
                await asyncio.shield(_protected_task(cleanup_completed_start(pane, *started)))
        raise
