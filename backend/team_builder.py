"""Standalone team editor. No layout, terminal service, control socket or session transitions."""

import asyncio
import socket

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.api import team_routes
from backend.api.dependencies import WEB
from backend.app_factory import guard
from backend.app_state import AppState
from backend.error_report import format_error
from backend.launcher import open_app
from backend.paths import runtime_dir
from backend.team_store import TeamStore

# Drafts live in Chrome local storage, so the origin must survive restarts.
BUILDER_PORT = 18791


def builder_operation(request: Request):
    if request.scope["endpoint"] not in {
        team_routes.get_teams, team_routes.provider_status, team_routes.list_sources,
        team_routes.preview_import, team_routes.review_draft, team_routes.generate_draft,
        team_routes.validate_teams, team_routes.preview_team, team_routes.create_profile,
        team_routes.edit_profile, team_routes.retire_member, team_routes.add_job_titles,
    }:
        raise HTTPException(404, "Unavailable in the standalone team builder")


def builder_app(root, port):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.termgrid = AppState(port=port)
    app.middleware("http")(guard)

    # Share the directory with TermGrid, without constructing a LayoutRuntime.
    def store():
        try:
            yield TeamStore(root)
        except (RuntimeError, OSError) as exc:
            raise HTTPException(409, format_error(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, format_error(exc)) from exc

    app.dependency_overrides[team_routes.team_store] = store
    app.include_router(team_routes.router, dependencies=[Depends(builder_operation)])
    app.mount("/static", StaticFiles(directory=WEB))

    @app.get("/")
    def index():
        return FileResponse(WEB / "team-builder.html")

    @app.get("/api/bootstrap")
    def bootstrap():
        return {"sessionToken": app.state.termgrid.token}

    return app


async def serve_builder(root, sock):
    port = sock.getsockname()[1]
    app = builder_app(root, port)
    server = uvicorn.Server(uvicorn.Config(app, log_config=None, access_log=False))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        while not server.started:
            if task.done():
                await task
                raise RuntimeError("Team builder could not start")
            await asyncio.sleep(0.02)
        profile = runtime_dir(root) / ".team-builder" / "browser-profile"
        profile.mkdir(parents=True, exist_ok=True)
        browser = open_app(f"http://127.0.0.1:{port}/", profile)
        await asyncio.to_thread(browser.wait)
    finally:
        server.should_exit = True
        await task


def launch_builder(root):
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            sock.bind(("127.0.0.1", BUILDER_PORT))
        except OSError as exc:
            raise RuntimeError(f"Team Builder is already open or port {BUILDER_PORT} is unavailable.") from exc
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            runner.run(serve_builder(root, sock))
    return 0
