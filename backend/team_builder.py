"""Manage teams and hand deployment to a separate launcher process."""

import asyncio
import json
import os
import socket
import subprocess
import sys

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.api import team_routes
from backend.app_factory import guard
from backend.api.inspector import register_inspector
from backend.app_state import AppState
from backend.launcher import desktop_executable, open_desktop
from backend.paths import STATIC_ROOT

# Drafts live in local storage, so the origin must survive restarts.
BUILDER_PORT = 18791


def builder_operation(request: Request):
    if request.scope["endpoint"] not in {
        team_routes.get_teams, team_routes.team_status, team_routes.provider_status, team_routes.list_sources,
        team_routes.preview_import, team_routes.review_draft, team_routes.generate_draft,
        team_routes.validate_teams, team_routes.preview_team, team_routes.create_profile,
        team_routes.edit_profile, team_routes.retire_member, team_routes.add_job_titles,
        team_routes.manage_profile, team_routes.projects, team_routes.update_project, team_routes.review_project,
    }:
        raise HTTPException(404, "Unavailable in the standalone team builder")


def deploy_team(store, body):
    from backend.team_operations import preflight_team
    from backend.team_projects import verify_project
    from backend.team_store import TeamConflict

    name, project = body.get("team"), body.get("project")
    with store.transaction():
        snapshot = store.snapshot()
        if not isinstance(name, str) or name not in snapshot["directory"]["teams"]:
            raise ValueError("Select a saved team.")
        if name in snapshot["activeTeams"]:
            raise TeamConflict(f"Team {name!r} is already running.")
        if name in snapshot["recoveryTeams"]:
            raise TeamConflict("Verify this team’s previous shutdown before deploying it again.")
        if body.get("revision") != snapshot["revision"]:
            raise TeamConflict("The directory changed. Refresh Team Builder before deploying.")
        layout = preflight_team(store, name)
        if project is not None:
            verify_project(store, name, project)
    env = os.environ.copy()
    env["DTU_DEPLOY_PROJECT"] = json.dumps(project, ensure_ascii=False)
    # Native picker and direct Python launches use different flags.
    enabled = body.get("chatFirst", True) is True
    env["DTU_CHAT_FIRST"] = env["TERMGRID_CHAT_FIRST"] = "1" if enabled else "0"
    launcher = env.pop("DTU_BUILDER_LAUNCHER", None)
    if launcher:
        command = [launcher, "--deploy", name]
    else:
        command = [sys.executable, "-m", "backend.launch_entry", "--config", str(layout.path)]
    start_deployment(command, store.root, env)
    return {"starting": name}


def start_deployment(command, root, env):
    subprocess.Popen(command, cwd=root, env=env, creationflags=subprocess.CREATE_NO_WINDOW)


def builder_app(root, port):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.termgrid = AppState(port=port)
    app.middleware("http")(guard)
    register_inspector(app, builder_root=root)

    # Share the directory with TermGrid, without constructing a LayoutRuntime.
    def store():
        yield from team_routes.open_team_store(root)

    app.dependency_overrides[team_routes.team_store] = store
    app.include_router(team_routes.router, dependencies=[Depends(builder_operation)])
    app.mount("/static", StaticFiles(directory=STATIC_ROOT))

    @app.post("/api/teams/deploy")
    def deploy(body: dict, directory: team_routes.RequestStore):
        return deploy_team(directory, body)

    @app.get("/")
    def index():
        return FileResponse(STATIC_ROOT / "team-builder.html")

    @app.get("/api/bootstrap")
    def bootstrap():
        return {"sessionToken": app.state.termgrid.token}

    return app


async def serve_builder(root, sock):
    port = sock.getsockname()[1]
    app = builder_app(root, port)
    launch_id = os.environ.pop("DTU_BUILDER_ID", None)
    if launch_id:
        @app.get("/api/builder-ready")
        def ready():
            return {"launch": launch_id}

    server = uvicorn.Server(uvicorn.Config(app, log_config=None, access_log=False))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        while not server.started:
            if task.done():
                await task
                raise RuntimeError("Team builder could not start")
            await asyncio.sleep(0.02)
        if launch_id:
            print(f"DTU_READY {launch_id} {port}", flush=True)
            # DTU owns the window. Its input pipe closes even on a launcher crash.
            await asyncio.to_thread(sys.stdin.buffer.read, 1)
            return
        browser = open_desktop(desktop_executable(root), port, builder=True)
        if await asyncio.to_thread(browser.wait):
            raise RuntimeError("Team Builder could not open in WebView2")
    finally:
        server.should_exit = True
        await task


def bind_builder(sock):
    # Reuse the lowest available origin so drafts survive a relaunch.
    for port in range(BUILDER_PORT, BUILDER_PORT + 32):
        try:
            sock.bind(("127.0.0.1", port))
            return
        except OSError as exc:
            if exc.winerror not in (10048, 10013):  # In use or exclusively reserved
                raise
    raise RuntimeError("No Team Builder port is available.")


def launch_builder(root):
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        bind_builder(sock)
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            runner.run(serve_builder(root, sock))
    return 0
