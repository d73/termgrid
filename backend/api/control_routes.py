import os

from fastapi import APIRouter, HTTPException, Request

from backend.api.dependencies import ServiceState, layout_runtime
from backend.app_state import AppState
from backend.lifecycle import Phase, session_review
from backend.panes import (
    PaneError,
    PaneNotFound,
    PaneProcessError,
    PaneShutdownTimeout,
    process_running,
)
from backend.paths import DIAGNOSTICS_LOG, INSTALL_ROOT, runtime_log_path
from backend.restart_notice import countdown

router = APIRouter()


@router.get("/api/control/status")
async def control_status(state: ServiceState):
    selected = state.selected_layout
    return {"service": "termgrid", "managed": state.shutdown is not None, "instanceId": state.instance_id,
            "pid": os.getpid(), "chatPort": selected.chat_port if selected else None,
            "port": state.port, "layoutPath": str(selected.path) if selected else None}


@router.post("/api/diagnostics")
async def report_diagnostic(state: ServiceState, request: Request):
    log_path = runtime_log_path(INSTALL_ROOT, DIAGNOSTICS_LOG, layout_runtime(state).config.profile)
    return await state.diagnostics.report(request, log_path.parent, INSTALL_ROOT)


@router.get("/api/control/team-sessions")
async def team_sessions(state: ServiceState):
    return session_review(state)


@router.post("/api/control/stop")
async def control_stop(state: ServiceState, force: bool = False, reviewed: str | None = None,
                       restarting: bool = False):
    check_stop(state, force, reviewed)
    if restarting:
        if state.restarting:
            raise HTTPException(409, "Restart already pending")
        state.restarting = True
        try:
            await countdown(state)
            check_stop(state, force, reviewed)
        finally:
            state.restarting = False
    try:
        state.lifecycle.disconnect(state)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"ok": True}


def check_stop(state: AppState, force: bool, reviewed: str | None):
    if state.shutdown is None or state.lifecycle.phase is not Phase.RUNNING:
        raise HTTPException(409, "Not a managed instance")
    if reviewed is not None and reviewed != session_review(state)["revision"]:
        raise HTTPException(409, "Sessions changed. Review the running team again.")
    if not force and any(p.status == "running" for p in state.panes.values()):
        raise HTTPException(409, "Running panes require --force")


def control_pane(state: AppState, pane_id):
    pane = state.panes.get(pane_id)
    if pane is None:
        raise PaneNotFound("Unknown pane")
    if pane.status == "starting" or pane.action_gate.locked():
        raise PaneError("Another action is in progress for this pane")
    return pane


def control_pane_error(exc: PaneError):
    if isinstance(exc, PaneNotFound):
        return HTTPException(404, str(exc))
    if isinstance(exc, PaneShutdownTimeout):
        return HTTPException(504, str(exc))
    if isinstance(exc, PaneProcessError):
        return HTTPException(409, "Cannot verify the pane process")
    return HTTPException(409, str(exc))


@router.get("/api/control/panes/{pane_id}")
async def control_pane_session(state: ServiceState, pane_id: str):
    try:
        pane = control_pane(state, pane_id)
        running = process_running(pane.process)
    except PaneError as exc:
        raise control_pane_error(exc) from exc
    return {"instanceId": state.instance_id, "paneId": pane_id,
            "sessionGeneration": pane.session_generation, "running": running}


@router.post("/api/control/panes/{pane_id}/stop")
async def control_stop_pane_session(state: ServiceState, pane_id: str, expected: dict):
    if expected.get("instanceId") != state.instance_id:
        raise HTTPException(409, "TermGrid instance changed")
    try:
        pane = control_pane(state, pane_id)
        generation = expected.get("sessionGeneration")

        def still_current():
            return state.panes.get(pane_id) is pane and pane.session_generation == generation

        async with pane.action_gate:
            if (pane.status == "starting" or pane.instance_id != state.instance_id
                    or not generation or not still_current()):
                raise PaneError("Pane session changed or could not be verified")
            outcome = await pane.shutdown(grace=5, still_current=still_current)
    except PaneError as exc:
        raise control_pane_error(exc) from exc
    return {"outcome": outcome}
