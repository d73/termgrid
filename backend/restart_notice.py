"""Announce explicit restarts only on authenticated presence connections."""

import asyncio

from backend.app_state import AppState


async def countdown(state: AppState, pane_id: str | None = None, title: str = "TermGrid"):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + 5
    for seconds in range(5, 0, -1):
        frame = {"type": "restart_countdown", "seconds": seconds, "paneId": pane_id, "title": title}
        # A stalled renderer must not hold the operation lock or other windows.
        await asyncio.gather(
            *(asyncio.wait_for(ws.send_json(frame), 0.5) for ws in tuple(state.restart_clients)),
            return_exceptions=True,
        )
        # A timer can wake up to one clock tick early. Recheck before advancing.
        target = deadline - (seconds - 1)
        while (remaining := target - loop.time()) > 0:
            await asyncio.sleep(remaining)
