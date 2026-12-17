"""Replay terminal history and coordinate live WebSocket input ownership."""

import asyncio
import json

from fastapi import WebSocketDisconnect

from backend.panes import enqueue_client


async def guarded_terminal_write(pane, owner, data, timeout=10):
    """Keep ownership locked until the actual write thread has finished."""
    async with pane.input_gate:
        if pane.owner is not owner:
            return
        worker = asyncio.create_task(asyncio.to_thread(pane.write, data))
        try:
            await asyncio.wait_for(asyncio.shield(worker), timeout)
        except TimeoutError:
            pane.status = "stopped"
            if pane.job:
                pane.job.close()
            try:  # noqa: SIM105 -- retain the pywinpty diagnostic context
                await worker
            except Exception:
                # pywinpty raises WinptyError when closing the job aborts I/O.
                pass
            raise RuntimeError("pane write timed out; pane stopped") from None


async def run_terminal_session(state, ws, pane):
    queue = asyncio.Queue(maxsize=16 if getattr(pane, "definition", {}).get("managedAgent") else 512)
    async with pane.input_gate:
        history = tuple(pane.buffer)
        quota_pause_at_connect = pane.quota_pause
        host = getattr(getattr(pane, "bridge", None), "host", None)
        managed = host.session.snapshot() if host and host.session else None
        exited_at_connect = pane.status == "exited"
        exit_code_at_connect = pane.exit_code if exited_at_connect else None
        initial_owner = pane.owner is None and not exited_at_connect
        if initial_owner:
            pane.owner = queue
        queue.put_nowait(("owner", initial_owner))
        pane.clients.add(queue)

    async def sender():
        _, owner = await queue.get()
        await ws.send_json({"inputOwner": owner})
        for item in history:
            await ws.send_bytes(item)
        if quota_pause_at_connect is not None:
            await ws.send_json({"quotaPause": quota_pause_at_connect})
        if managed:
            await ws.send_json({"managed": managed})
        await ws.send_json({"replayEnd": True})
        if exited_at_connect:
            await ws.send_json({"exit": exit_code_at_connect})
            await ws.close()
            return
        while True:
            kind, value = await queue.get()
            if kind == "bytes":
                await ws.send_bytes(value)
            elif kind == "exit":
                await ws.send_json({"exit": value})
            elif kind == "owner":
                await ws.send_json({"inputOwner": value})
            elif kind == "quota_pause":
                await ws.send_json({"quotaPause": value})
            elif kind in ("managed", "managedResult"):
                await ws.send_json({kind: value})
            elif kind == "started":
                await ws.send_json({"started": True})
            else:
                await ws.close(code=1013)
                return

    task = asyncio.create_task(sender())
    try:
        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                break
            if message.get("bytes") is not None:
                if getattr(pane, "definition", {}).get("managedAgent"):
                    continue
                data = message["bytes"]
                if len(data) > 65536:
                    await ws.close(code=1009)
                    break
                try:
                    write = asyncio.create_task(
                        guarded_terminal_write(pane, queue, data.decode("utf-8", errors="replace"))
                    )
                    # A disconnected/cancelled socket must not cancel the gate owner.
                    write.add_done_callback(lambda task: None if task.cancelled() else task.exception())
                    await asyncio.shield(write)
                except (RuntimeError, OSError, EOFError):
                    await ws.close(code=1011)
                    break
            elif message.get("text"):
                try:
                    event = json.loads(message["text"])
                    if not isinstance(event, dict):
                        raise ValueError("terminal control frame must be an object")
                    if "managed" in event:
                        async with pane.input_gate:
                            host = getattr(getattr(pane, "bridge", None), "host", None)
                            result = host.command(event["managed"]) if host and pane.owner is queue else "denied"
                            enqueue_client(pane.clients, queue, ("managedResult", result))
                    elif event.get("focus") is True:
                        async with pane.input_gate:
                            if enqueue_client(pane.clients, queue, ("owner", True)):
                                pane.owner = queue
                                for peer in tuple(pane.clients - {queue}):
                                    enqueue_client(pane.clients, peer, ("owner", False))
                    elif "resize" in event:
                        cols, rows = event["resize"]
                        if type(cols) is int and type(rows) is int and 2 <= cols <= 500 and 1 <= rows <= 300:
                            async with pane.input_gate:
                                if pane.owner is queue:
                                    await asyncio.to_thread(pane.resize, cols, rows)
                except (ValueError, TypeError, KeyError, json.JSONDecodeError):
                    await ws.close(code=1003)
                    break
    except WebSocketDisconnect:
        pass
    finally:
        async with pane.input_gate:
            if pane.owner is queue:
                pane.owner = None
        pane.clients.discard(queue)
        state.presence.disconnected(ws)
        task.cancel()
