from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from backend.api.dependencies import ServiceState
from backend.app_state import AppState
from backend.core import local_headers
from backend.terminal_session import run_terminal_session

ticket_router = APIRouter()
router = APIRouter()


@ticket_router.post("/api/ws-ticket")
async def ticket(state: ServiceState, body: dict):
    if body.get("purpose") == "presence":
        scope = "presence"
    else:
        pane_id = body.get("paneId")
        if not isinstance(pane_id, str) or pane_id not in state.panes:
            raise HTTPException(404, "Unknown pane")
        scope = "pane:" + pane_id
    return {"ticket": state.tickets.issue(scope)}


async def authorize_socket(state: AppState, ws, scope):
    host, origin = ws.headers.get("host", ""), ws.headers.get("origin")
    if (
        not ws.client
        or ws.client.host not in ("127.0.0.1", "::1")
        or not origin
        or not local_headers(host, origin, state.port)
        or not state.tickets.consume(ws.query_params.get("ticket", ""), scope)
    ):
        await ws.close(code=1008)
        return False
    await ws.accept()
    state.presence.connected(ws)
    return True


@router.websocket("/ws/presence")
async def presence_socket(state: ServiceState, ws: WebSocket):
    if not await authorize_socket(state, ws, "presence"):
        return
    state.restart_clients.add(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        state.restart_clients.discard(ws)
        state.presence.disconnected(ws)


@router.websocket("/ws/term/{pane_id}")
async def terminal_socket(state: ServiceState, ws: WebSocket, pane_id: str):
    pane = state.panes.get(pane_id)
    if not pane or not await authorize_socket(state, ws, "pane:" + pane_id):
        if not pane:
            await ws.close(code=1008)
        return
    await run_terminal_session(state, ws, pane)
