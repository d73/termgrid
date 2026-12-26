import asyncio
import contextlib
import os
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.api import control_routes, pane_routes, settings_routes, team_routes, ws_routes
from backend.api.dependencies import get_app_state
from backend.api.inspector import register_inspector
from backend.app_state import AppState
from backend.core import Presence, local_headers, token_matches
from backend.diagnostics import PARSER_DIAGNOSTICS_ENV, ParserDiagnostics
from backend.instance_lock import service_lock
from backend.layout_runtime import LayoutRuntime
from backend.lifecycle import ApplicationLifecycle, Phase
from backend.pane_autostart import start_automatic
from backend.pane_start import close_pane_bridge
from backend.pane_sync import create_runtime_pane
from backend.panes import starts_automatically
from backend.shutdown_progress import ShutdownProgress
from backend.paths import (
    INSTALL_ROOT,
    PARSER_DIAGNOSTICS_LOG,
    STATIC_ROOT,
    configured_layout_path,
    managed_team,
    runtime_log_path,
)


async def presence_watch(state: AppState):
    if state.layout and state.layout.config.keep_running_without_browser:
        return
    while True:
        await asyncio.sleep(1)
        if state.presence.expired() and state.shutdown:
            if state.lifecycle.phase is Phase.RUNNING:
                state.lifecycle.disconnect(state)
            return


@asynccontextmanager
async def lifespan(app):
    state = app.state.termgrid
    with service_lock(INSTALL_ROOT) if state.selected_layout is None else contextlib.nullcontext():
        async with layout_session(state):
            try:
                yield
            finally:
                if state.workspace:
                    await state.workspace.close()


@asynccontextmanager
async def layout_session(state, *, parent=None):
    if state.lifecycle.phase is Phase.DISCONNECTED:
        state.lifecycle = ApplicationLifecycle()
    selected = state.selected_layout
    state.layout = selected or LayoutRuntime(configured_layout_path(), INSTALL_ROOT)
    if selected is None and managed_team(INSTALL_ROOT, state.layout.path) is not None:
        raise RuntimeError("Use the TermGrid launcher or control CLI to start a managed team.")
    state.layout.check_disk()
    state.presence = parent.presence if parent else Presence()
    state.panes.clear()
    loop = asyncio.get_running_loop()
    parser = None
    if os.environ.get(PARSER_DIAGNOSTICS_ENV) == "1":
        parser_path = runtime_log_path(INSTALL_ROOT, PARSER_DIAGNOSTICS_LOG, state.layout.config.profile)
        parser = ParserDiagnostics(parser_path.parent, INSTALL_ROOT, loop)
    state.parser_diagnostics = parser
    for definition in state.layout.config.panes:
        pane = create_runtime_pane(state, state.layout, definition)
        if starts_automatically(definition):
            pane.lifecycle.starting()
        state.panes[definition["id"]] = pane
    task = None
    automatic = None
    parser_task = asyncio.create_task(parser.run()) if parser else None
    try:
        automatic = asyncio.create_task(start_automatic(list(state.panes.values())))
        if parent is None:
            task = asyncio.create_task(presence_watch(state))
        state.lifecycle.started()
        yield
    finally:
        progress = state.progress
        progress.start(state)
        progress.run("freeze", state.lifecycle.freeze, state)
        try:
            with progress.step("cancel"):
                if automatic:
                    automatic.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await automatic
                if task:
                    task.cancel()
            # Let bridge clients exit gracefully before closing their owned process trees.
            with progress.step("request"):
                for pane in state.panes.values():
                    if pane.bridge:
                        pane.bridge.request_shutdown()
            for _ in range(20):
                if not any(p.bridge and p.process and p.process.isalive() for p in state.panes.values()):
                    break
                await asyncio.sleep(0.1)
            await finish_shutdown(list(state.panes.values()), progress)
        finally:
            with progress.step("parser"):
                if parser is not None and parser_task is not None:
                    parser.close()
                    await parser_task
            state.parser_diagnostics = None
            state.layout = None
        progress.run("verify", state.lifecycle.verify_exit, state.panes.values())


async def finish_shutdown(panes, progress=None):
    """Share the process and reader wait budgets across all panes."""
    progress = progress or ShutdownProgress()
    with progress.step("stop"):
        for pane in panes:
            pane.stop(grace=2)
    loop = asyncio.get_running_loop()
    deadline = loop.time() + 6
    with progress.step("connections"):
        async with asyncio.timeout_at(deadline):
            async with asyncio.TaskGroup() as group:
                for pane in panes:
                    group.create_task(close_pane_bridge(pane))
    while any(p.process and p.process.isalive() for p in panes) and loop.time() < deadline:
        await asyncio.sleep(0.1)
    reader_deadline = time.monotonic() + 2

    def join_reader(reader):
        reader.join(max(0, reader_deadline - time.monotonic()))

    readers = [p.reader for p in panes if p.reader]
    with progress.step("readers"):
        await asyncio.gather(*(asyncio.to_thread(join_reader, reader) for reader in readers))
        if progress.child and any(reader.is_alive() for reader in readers):
            progress.fail("readers", "Output readers timed out.")


async def guard(request, call_next):
    state = get_app_state(request)
    request.state.termgrid = state
    host, origin = request.headers.get("host", ""), request.headers.get("origin")
    if request.client.host not in ("127.0.0.1", "::1") or not local_headers(host, origin, state.port):
        response = JSONResponse({"error": "invalid host or origin"}, status_code=403)
    elif (request.url.path.startswith("/inspector/")
          and request.headers.get("sec-fetch-site") not in (None, "same-origin", "none")):
        response = JSONResponse({"error": "same origin required"}, status_code=403)
    elif request.url.path.startswith("/api/control/") and not token_matches(
        request.headers.get("x-control-token"), state.control_token
    ):
        response = JSONResponse({"error": "control token required"}, status_code=403)
    elif (
        not request.url.path.startswith("/api/control/")
        and request.method in ("POST", "PUT", "PATCH", "DELETE")
        and (origin is None or not token_matches(request.headers.get("x-termgrid-token"), state.token))
    ):
        response = JSONResponse({"error": "origin or session token required"}, status_code=403)
    elif state.workspace and state.workspace.busy and request.url.path not in (
        "/api/heartbeat", "/api/ws-ticket", "/api/diagnostics", "/api/teams/deployment"
    ):
        response = JSONResponse({"detail": "Team change in progress."}, status_code=503)
    elif state.lifecycle.phase is Phase.DISCONNECTING:
        response = JSONResponse({"detail": "Disconnecting sessions."}, status_code=503)
    else:
        response = await call_next(request)
    policy = (
        "default-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    )
    sources = getattr(request.state, "frame_sources", "'none'")
    editor = "/static/design/Theme-Editor.html"
    if response.status_code == 200 and request.url.path in ("/", "/static/index.html", "/static/team-builder.html"):
        tools = f"http://{host}{editor} http://{host}/inspector/"
        sources = tools if sources == "'none'" else f"{tools} {sources}"
    elif response.status_code == 200 and request.url.path == "/inspector/":
        policy = policy.replace("frame-ancestors 'none'", "frame-ancestors 'self'")
    elif response.status_code == 200 and request.url.path == editor:
        # The offline editor contains its own scripts, fonts and srcdoc preview.
        # It has no reason to connect to any service, including the local API.
        policy = (
            "default-src 'none'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'; "
            "script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; font-src data:"
        )
        sources = "'self'"
    response.headers["Content-Security-Policy"] = f"{policy}; frame-src {sources}"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response


def create_app() -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.termgrid = AppState()
    if STATIC_ROOT.is_dir():
        app.mount("/static", StaticFiles(directory=STATIC_ROOT), name="static")
    app.middleware("http")(guard)
    register_inspector(app)
    # Keep ticket issuance before pane actions and sockets after them.
    app.include_router(control_routes.router)
    app.include_router(settings_routes.router)
    app.include_router(team_routes.router)
    app.include_router(ws_routes.ticket_router)
    app.include_router(pane_routes.router)
    app.include_router(ws_routes.router)
    return app
