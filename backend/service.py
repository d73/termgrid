"""Termgrid's guarded loopback API and PTY WebSocket transport."""

import asyncio
import contextlib
import json
import logging
import os
import re
import secrets
import time
from contextlib import asynccontextmanager
from functools import partial
from graphlib import TopologicalSorter
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.requests import HTTPConnection

from backend.app_state import AppState
from backend.bridge import PaneBridge
from backend.core import Presence, local_headers, token_matches
from backend.diagnostics import PARSER_DIAGNOSTICS_ENV, ParserDiagnostics
from backend.error_report import format_error
from backend.instance import Profile, control_files
from backend.instance_lock import InstanceBusy, InstanceLock
from backend.layout_config import WORKSPACE_LAYOUT_OPTIONS, workspace_layout_option_error
from backend.layout_runtime import LayoutConflict, LayoutRuntime
from backend.panes import (
    Pane,
    PaneError,
    PaneNotFound,
    PaneProcessError,
    PaneShutdownTimeout,
    enqueue_client,
    process_running,
    starts_automatically,
    wait_for_process_exit,
)
from backend.path_migration import migrate_logs, open_runtime_log
from backend.paths import (
    DIAGNOSTICS_LOG,
    PARSER_DIAGNOSTICS_LOG,
    app_root,
    configured_layout_path,
    runtime_log_path,
    select_layout,
    static_root,
)
from backend.ports import claim_port
from backend.service_readiness import ServiceUnavailable, wait_for_service
from backend import startup_hook
from backend.startup_hook import reject_recursive_launch, run_startup_hook
from backend.state_io import write_text

ROOT = app_root()
WEB = static_root(ROOT, os.environ)
router = APIRouter()


def get_app_state(connection: HTTPConnection) -> AppState:
    return connection.app.state.termgrid


ServiceState = Annotated[AppState, Depends(get_app_state)]


def layout_runtime(state: AppState):
    if state.layout is None:
        raise HTTPException(503, "The selected layout is not loaded")
    return state.layout


def valid_pane_name(name):
    return isinstance(name, str) and bool(name.strip()) and len(name) <= 80 and all(ord(c) >= 32 for c in name)


def valid_workspace_id(workspace_id):
    return isinstance(workspace_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,48}", workspace_id)


async def presence_watch(state: AppState):
    if state.layout and state.layout.config.keep_running_without_browser:
        return
    while True:
        await asyncio.sleep(1)
        if state.presence.expired() and state.shutdown:
            state.shutdown()
            return


async def cleanup_completed_start(pane, process, bridge):
    """Stop only the canceled start, never a replacement using the same pane."""
    async with pane.input_gate:
        if pane.process is process and pane.bridge is bridge:
            pane.stop()
            if pane.bridge:
                await pane.bridge.close()
                pane.bridge = None
                pane.bridge_env = {}


async def start_pane(pane):
    """Start one pane and its optional authenticated bridge; clean up on failure."""
    cwd = pane.definition.get('cwd')
    if cwd is not None and not Path(cwd).is_dir():
        raise PaneError(f"Working directory does not exist: {Path(cwd).resolve()}")
    if process_running(pane.process):
        raise PaneError("pane is still running or stopping")
    executable = Path(pane.definition["command"][0])
    if executable.is_absolute() and not executable.is_file():
        raise PaneError(f"Executable does not exist: {executable}")
    cancelled = asyncio.Event()
    started = False
    started_process = None
    started_bridge = None

    async def finish_start():
        nonlocal started, started_process, started_bridge
        try:
            await asyncio.wait_for(pane.input_gate.acquire(), 1)
        except TimeoutError as exc:
            raise PaneError("pane input is still in progress") from exc
        try:
            if cancelled.is_set():
                return
            if process_running(pane.process):
                raise PaneError("pane is still running or stopping")
            try:
                if pane.bridge:
                    await pane.bridge.close()
                    pane.bridge = None
                    pane.bridge_env = {}
                pane.screen = None
                if pane.definition.get("ptyBridge") is True:
                    pane.bridge = PaneBridge(pane)
                    pane.bridge_env = await pane.bridge.start()
                if cancelled.is_set():
                    return
                await asyncio.to_thread(pane.start, input_gate_held=True)
                started = True
                started_process = pane.process
                started_bridge = pane.bridge
                if pane.status == "running":
                    for queue in tuple(pane.clients):
                        enqueue_client(pane.clients, queue, ("started", None))
            except BaseException:
                if pane.bridge:
                    await pane.bridge.close()
                    pane.bridge = None
                    pane.bridge_env = {}
                raise
            finally:
                if cancelled.is_set():
                    pane.stop()
                    if pane.bridge:
                        await pane.bridge.close()
                        pane.bridge = None
                        pane.bridge_env = {}
        finally:
            pane.input_gate.release()

    worker = asyncio.create_task(finish_start())
    worker.add_done_callback(lambda task: None if task.cancelled() else task.exception())
    try:
        await asyncio.shield(worker)
    except asyncio.CancelledError:
        cancelled.set()
        if worker.done() and started:
            cleanup = asyncio.create_task(cleanup_completed_start(pane, started_process, started_bridge))
            cleanup.add_done_callback(lambda task: None if task.cancelled() else task.exception())
            await asyncio.shield(cleanup)
        try:  # noqa: SIM105 -- cancellation must be propagated after worker cleanup
            await asyncio.shield(worker)
        except Exception:
            pass  # The cancelled caller receives cancellation after cleanup.
        raise


def record_start_failure(pane, exc):
    pane.status = "failed"
    pane_id = pane.definition["id"]
    cwd = pane.definition.get("cwd", "not specified")
    reason = "".join(c if c.isprintable() else " " for c in str(exc))
    context = "".join(c if c.isprintable() else " " for c in f"Pane {pane_id}. Working directory: {cwd}")
    pane.start_error = format_error("Startup failed:", reason, context)


async def wait_for_pane_bridge(pane):
    if pane.bridge:
        try:
            timeout = pane.definition.get("readyTimeout", 45)
            await asyncio.wait_for(pane.bridge.startup_finished.wait(), timeout)
        except TimeoutError:
            logging.getLogger(__name__).warning(
                "Pane %s did not connect to its bridge; continuing startup", pane.definition["id"],
            )


async def start_automatic(panes):
    """Start enabled panes in dependency order without blocking on pending service checks."""
    automatic = {pane.definition["id"]: pane for pane in panes if starts_automatically(pane.definition)}
    dependencies = {pane_id: [value for value in pane.definition.get("readyAfter", []) if value in automatic]
                    for pane_id, pane in automatic.items()}
    remaining = list(TopologicalSorter(dependencies).static_order())
    requirements = {pane_id: pane.definition.get("requiresServices", []) for pane_id, pane in automatic.items()}
    services = {service["name"]: service for entries in requirements.values() for service in entries}
    completed = set()
    waited = set()
    async with asyncio.TaskGroup() as group:
        checks = {name: group.create_task(wait_for_service(service)) for name, service in services.items()}
        while remaining:
            pending_checks = set()
            for pane_id in remaining:
                if any(value not in completed for value in dependencies[pane_id]):
                    continue
                pane_checks = [checks[service["name"]] for service in requirements[pane_id]]
                unfinished = {check for check in pane_checks if not check.done()}
                if unfinished:
                    pending_checks.update(unfinished)
                    continue
                pane = automatic[pane_id]
                error = next((check.result() for check in pane_checks if check.result()), None)
                try:
                    if error:
                        raise ServiceUnavailable(error)
                    for prerequisite in dependencies[pane_id]:
                        if prerequisite in waited:
                            continue
                        waited.add(prerequisite)
                        await wait_for_pane_bridge(automatic[prerequisite])
                    pane.start_error = None
                    await start_pane(pane)
                except Exception as exc:
                    record_start_failure(pane, exc)
                    logging.getLogger(__name__).error("Auto-start failed for pane %s: %s", pane_id, exc)
                completed.add(pane_id)
                remaining.remove(pane_id)
                if not error:
                    await asyncio.sleep(0.5)
                break
            else:
                await asyncio.wait(pending_checks, return_when=asyncio.FIRST_COMPLETED)


@asynccontextmanager
async def lifespan(app):
    state = app.state.termgrid
    selected = state.selected_layout
    state.layout = selected or LayoutRuntime(configured_layout_path(), ROOT)
    state.layout.check_disk()
    state.presence = Presence()
    state.panes.clear()
    loop = asyncio.get_running_loop()
    parser = None
    if os.environ.get(PARSER_DIAGNOSTICS_ENV) == "1":
        parser_path = runtime_log_path(ROOT, PARSER_DIAGNOSTICS_LOG, state.layout.config.profile)
        parser = ParserDiagnostics(parser_path.parent, ROOT, loop)
    state.parser_diagnostics = parser
    for definition in state.layout.config.panes:
        pane = Pane(definition, loop, instance_id=state.instance_id, parser_diagnostics=parser)
        if starts_automatically(definition):
            pane.status = "starting"
        state.panes[definition["id"]] = pane
    task = None
    automatic = None
    parser_task = asyncio.create_task(parser.run()) if parser else None
    try:
        automatic = asyncio.create_task(start_automatic(list(state.panes.values())))
        task = asyncio.create_task(presence_watch(state))
        yield
    finally:
        try:
            if automatic:
                automatic.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await automatic
            if task:
                task.cancel()
            # Let bridge clients exit gracefully before closing their owned process trees.
            for pane in state.panes.values():
                if pane.bridge:
                    pane.bridge.request_shutdown()
            for _ in range(20):
                if not any(p.bridge and p.process and p.process.isalive() for p in state.panes.values()):
                    break
                await asyncio.sleep(0.1)
            for pane in state.panes.values():
                pane.stop(grace=2)
                if pane.bridge:
                    await pane.bridge.close()
            for _ in range(60):
                if not any(p.process and p.process.isalive() for p in state.panes.values()):
                    break
                await asyncio.sleep(0.1)
            for pane in state.panes.values():
                if pane.reader:
                    await asyncio.to_thread(pane.reader.join, 2)
        finally:
            if parser is not None:
                parser.close()
                await parser_task
            state.parser_diagnostics = None
            state.layout = None


async def guard(request, call_next):
    state = get_app_state(request)
    host, origin = request.headers.get("host", ""), request.headers.get("origin")
    if request.client.host not in ("127.0.0.1", "::1") or not local_headers(host, origin, state.port):
        response = JSONResponse({"error": "invalid host or origin"}, status_code=403)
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
    else:
        response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/api/control/status")
async def control_status(state: ServiceState):
    selected = state.selected_layout
    return {"service": "termgrid", "managed": state.shutdown is not None, "instanceId": state.instance_id,
            "port": state.port, "layoutPath": str(selected.path) if selected else None}


@router.post("/api/diagnostics")
async def report_diagnostic(state: ServiceState, request: Request):
    log_path = runtime_log_path(ROOT, DIAGNOSTICS_LOG, layout_runtime(state).config.profile)
    return await state.diagnostics.report(request, log_path.parent, ROOT)


@router.post("/api/control/stop")
async def control_stop(state: ServiceState, force: bool = False):
    if state.shutdown is None:
        raise HTTPException(409, "Not a managed instance")
    if not force and any(p.status == "running" for p in state.panes.values()):
        raise HTTPException(409, "Running panes require --force")
    state.shutdown()
    return {"ok": True}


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


@router.get("/")
async def index():
    if not (WEB / "index.html").is_file():
        raise HTTPException(503, "Frontend not installed")
    return FileResponse(WEB / "index.html")


def pane_job_titles(runtime):
    titles = {}
    for pane in runtime.config.panes:
        if "job_title" in pane:
            titles.setdefault(pane["template"], set()).add(pane["job_title"])
    return {template: sorted(values, key=lambda value: (value.casefold(), value))
            for template, values in titles.items()}


def editor_catalog(runtime):
    titles = pane_job_titles(runtime)
    return [recipe | {"jobTitles": titles.get(recipe["id"], [])}
            if recipe["kind"] != "shell" and recipe["usesJobTitle"] else recipe
            for recipe in runtime.config.catalog.metadata]


def editor_pane(pane):
    snapshot = pane.snapshot()
    if "job_title" in pane.definition:
        snapshot["job_title"] = pane.definition["job_title"]
    return snapshot


@router.get("/api/bootstrap")
async def bootstrap(state: ServiceState):
    runtime = layout_runtime(state)
    await prune_unplaced_panes(state, runtime)
    catalog = editor_catalog(runtime)
    return {
        "settings": runtime.settings(),
        "settingsDefaults": runtime.config.settings_defaults,
        "profile": runtime.config.profile,
        "catalog": catalog,
        "catalogName": runtime.catalog_path.name,
        "revision": runtime.revision,
        "shells": [{"id": recipe["id"], "label": recipe["label"]} for recipe in catalog if recipe["kind"] == "shell"],
        "defaultCwd": str(ROOT.parent),
        "currentCwd": os.getcwd(),
        "panes": [editor_pane(state.panes[definition["id"]]) for definition in runtime.config.panes],
        "replayBoundary": True,
        "sessionToken": state.token,
        "notice": "",
    }


@router.get("/api/health")
async def health():
    return {"ok": True, "app": "termgrid"}


def validate_settings(settings):
    if not isinstance(settings, dict) or settings.get("version", 1) != 1:
        raise ValueError("Invalid settings version")
    if len(json.dumps(settings)) > 1024 * 1024:
        raise HTTPException(413, "Settings exceed 1 MiB")
    workspaces = settings.get("workspaces")
    if not isinstance(workspaces, list):
        raise ValueError("Workspaces must be a list")
    workspace_ids, placed = set(), set()
    for space in workspaces:
        if (not isinstance(space, dict) or not valid_workspace_id(space.get("id"))
                or not valid_pane_name(space.get("name")) or not isinstance(space.get("layout"), dict)):
            raise ValueError("Invalid workspace settings")
        space_id, layout = space["id"], space["layout"]
        if space_id in workspace_ids or placed.intersection(layout):
            raise ValueError("Workspace IDs and pane placements must be unique")
        if space.get("maximized") is not None and space["maximized"] not in layout:
            raise ValueError("Maximized pane must belong to its workspace")
        for key in WORKSPACE_LAYOUT_OPTIONS:
            if key in space and (error := workspace_layout_option_error(key, space[key])):
                raise ValueError(f"Workspace {space['name']!r}: {error}")
        workspace_ids.add(space_id)
        placed.update(layout)
    if settings.get("activeWorkspaceId") is not None and settings["activeWorkspaceId"] not in workspace_ids:
        raise ValueError("Active workspace must belong to this layout")


def pane_busy(pane):
    return pane.status == "starting" or pane.action_gate.locked() or pane.input_gate.locked()


def pane_running(pane):
    return pane.process is not None and pane.process.isalive()


async def prune_unplaced_panes(state: AppState, runtime):
    placed = {definition["id"] for definition in runtime.config.panes}
    for pane_id in state.panes.keys() - placed:
        pane = state.panes.get(pane_id)
        if pane is None or pane_busy(pane) or pane_running(pane):
            continue
        async with pane.action_gate:
            if pane.bridge:
                await pane.bridge.close()
                pane.bridge = None
                pane.bridge_env = {}
            state.panes.pop(pane_id, None)


def check_process_changes(state: AppState, candidate):
    definitions = {definition["id"]: definition for definition in candidate.panes}
    unplaced = 0
    for pane_id, pane in state.panes.items():
        definition = definitions.get(pane_id)
        if definition is None:
            unplaced += pane_running(pane) or pane_busy(pane)
        elif definition != pane.definition and pane_busy(pane):
            raise LayoutConflict(f"Wait until {pane.definition['title']} finishes its current action before editing it.")
    if len(definitions) + unplaced > 32:
        raise ValueError("The 32-pane limit includes running panes in closed workspaces")


def sync_panes(state: AppState, runtime):
    definitions = {definition["id"]: definition for definition in runtime.config.panes}
    for pane_id in state.panes.keys() - definitions.keys():
        pane = state.panes[pane_id]
        if not pane_busy(pane) and not pane_running(pane) and pane.bridge is None:
            del state.panes[pane_id]
    for pane_id, definition in definitions.items():
        pane = state.panes.get(pane_id)
        if pane is None:
            state.panes[pane_id] = Pane(
                definition, asyncio.get_running_loop(), instance_id=state.instance_id,
                parser_diagnostics=state.parser_diagnostics,
            )
        else:
            pane.definition = definition


def commit_layout(state: AppState, revision, edit):
    runtime = layout_runtime(state)
    try:
        runtime.check_revision(revision)
        runtime.commit(edit(runtime), validate=partial(check_process_changes, state))
    except LayoutConflict as exc:
        raise HTTPException(409, {
            "code": "layout_conflict", "message": format_error(exc), "revision": runtime.revision,
        }) from exc
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, format_error("Invalid layout:", exc)) from exc
    except OSError as exc:
        raise HTTPException(409, format_error("Could not save session selection:", exc)) from exc
    sync_panes(state, runtime)
    return {"settings": runtime.settings(), "revision": runtime.revision, "catalog": editor_catalog(runtime)}


@router.put("/api/settings")
async def put_settings(state: ServiceState, body: dict):
    settings = body.get("settings")

    def edit(runtime):
        validate_settings(settings)
        return runtime.settings_update(settings)

    return commit_layout(state, body.get("revision"), edit)


@router.post("/api/heartbeat")
async def heartbeat(state: ServiceState, body: dict):
    client = body.get("clientId")
    if not isinstance(client, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", client):
        raise HTTPException(400, "Invalid clientId")
    state.presence.heartbeat(client)
    return {"ok": True}


@router.post("/api/ws-ticket")
async def ticket(state: ServiceState, body: dict):
    if body.get("purpose") == "presence":
        scope = "presence"
    else:
        pane_id = body.get("paneId")
        if pane_id not in state.panes:
            raise HTTPException(404, "Unknown pane")
        scope = "pane:" + pane_id
    return {"ticket": state.tickets.issue(scope)}


def pane_fields(runtime, body, *, current=None):
    name = body.get("name", current["title"] if current else None)
    if not valid_pane_name(name):
        raise ValueError("Enter a pane name of at most 80 characters")
    template = body.get("template", current["template"] if current else None)
    catalog = {recipe["id"]: recipe for recipe in runtime.config.catalog.metadata}
    if not isinstance(template, str) or template not in catalog:
        raise ValueError("Choose a pane recipe from the template catalog")
    recipe = catalog[template]
    if current and template != current["template"] and (
        recipe["kind"] != "shell" or catalog[current["template"]]["kind"] != "shell"
    ):
        raise ValueError("An existing pane can only switch between shell recipes")
    fields = {"name": name, "template": template}
    if recipe["kind"] != "shell" and recipe["usesJobTitle"]:
        previous = current.get("job_title") if current else None
        title = body.get("job_title", previous)
        if not isinstance(title, str) or title not in pane_job_titles(runtime).get(template, ()):
            raise ValueError("Select a job title.")
        if title != previous:
            fields["job_title"] = title
    if "autoStart" in body:
        if type(body["autoStart"]) is not bool:
            raise ValueError("Invalid auto-start setting")
        fields["autoStart"] = body["autoStart"]
    if recipe["kind"] == "shell" and recipe.get("configurable", False):
        for api_field, config_field, expected_type in (
            ("cwd", "cwd", str), ("command", "startupCommand", str), ("elevated", "elevated", bool),
        ):
            if api_field in body:
                value = body[api_field]
                if type(value) is not expected_type or (isinstance(value, str) and "\x00" in value):
                    raise ValueError(f"Invalid pane {api_field}")
                fields[config_field] = value
    return fields


@router.post("/api/panes")
async def create_pane(state: ServiceState, body: dict):
    workspace_id = body.get("workspaceId")
    if not valid_workspace_id(workspace_id):
        raise HTTPException(400, "Choose a valid workspace")
    pane_id = "pane-" + secrets.token_hex(12)

    def edit(runtime):
        definition = pane_fields(runtime, body) | {"id": pane_id}
        return runtime.pane_add(workspace_id, body.get("workspaceName"), definition)

    updated = commit_layout(state, body.get("revision"), edit)
    return updated | {"pane": editor_pane(state.panes[pane_id])}


@router.put("/api/panes/{pane_id}")
async def update_pane(state: ServiceState, pane_id: str, body: dict):
    def edit(runtime):
        pane = state.panes.get(pane_id)
        if pane is None:
            raise PaneNotFound("Unknown pane")
        return runtime.pane_update(pane.definition, pane_fields(runtime, body, current=pane.definition))

    try:
        updated = commit_layout(state, body.get("revision"), edit)
    except PaneNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    return updated | {"pane": editor_pane(state.panes[pane_id])}


async def start_pane_action(pane):
    if process_running(pane.process):
        raise PaneError("pane is still running or stopping")
    await start_with_requirements(pane)


async def stop_pane_action(pane):
    await pane.shutdown(grace=5)


async def restart_pane_action(state: AppState, pane_id, pane):
    await stop_pane_action(pane)
    await wait_for_process_exit(pane.process, 6)
    if state.panes.get(pane_id) is not pane:
        raise PaneNotFound("Unknown pane or action")
    await start_with_requirements(pane)


async def start_with_requirements(pane):
    pane.start_error = None
    requirements = pane.definition.get("requiresServices", [])
    if requirements:
        results = await asyncio.gather(*(wait_for_service(item) for item in requirements))
        for error in results:
            if error:
                raise ServiceUnavailable(error)
    await start_pane(pane)


@router.post("/api/panes/{pane_id}/{action}")
async def pane_action(state: ServiceState, pane_id: str, action: str):
    pane = state.panes.get(pane_id)
    if not pane or action not in ("start", "stop", "restart"):
        raise HTTPException(404, "Unknown pane or action")
    if action != "stop" and state.layout and not any(
        definition["id"] == pane_id for definition in state.layout.config.panes
    ):
        raise HTTPException(404, "This pane is no longer in the layout")
    if pane.status == "starting":
        raise HTTPException(409, "Pane is starting; try again when startup finishes")
    if pane.action_gate.locked():
        raise HTTPException(409, "Another action is in progress for this pane")
    async with pane.action_gate:
        try:
            if action == "start":
                await start_pane_action(pane)
            elif action == "stop":
                await stop_pane_action(pane)
            else:
                await restart_pane_action(state, pane_id, pane)
        except PaneNotFound as exc:
            raise HTTPException(404, str(exc)) from exc
        except ServiceUnavailable as exc:
            record_start_failure(pane, exc)
            raise HTTPException(409, format_error("Pane action failed:", exc)) from exc
        except (PaneError, OSError) as exc:
            raise HTTPException(409, format_error("Pane action failed:", exc)) from exc
    return {"pane": pane.snapshot()}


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
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        state.presence.disconnected(ws)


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


@router.websocket("/ws/term/{pane_id}")
async def terminal_socket(state: ServiceState, ws: WebSocket, pane_id: str):
    pane = state.panes.get(pane_id)
    if not pane or not await authorize_socket(state, ws, "pane:" + pane_id):
        if not pane:
            await ws.close(code=1008)
        return
    queue = asyncio.Queue(maxsize=512)
    async with pane.input_gate:
        history = tuple(pane.buffer)
        quota_pause_at_connect = pane.quota_pause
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
                    if event.get("focus") is True:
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


def create_app() -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.termgrid = AppState()
    if WEB.is_dir():
        app.mount("/static", StaticFiles(directory=WEB), name="static")
    app.middleware("http")(guard)
    app.include_router(router)
    return app


app = create_app()


def main():
    import sys

    import uvicorn

    from backend.control import ServiceStartupEvents

    startup_events = ServiceStartupEvents()
    reject_recursive_launch()
    migrate_logs(ROOT)
    selected = LayoutRuntime(select_layout(ROOT, migrate=True), ROOT, allow_missing_workspaces=None)
    profile = Profile.for_launch(ROOT, selected.config)
    data = profile.data
    app = create_app()
    state = app.state.termgrid
    defaults = selected.config._defaults
    data.mkdir(parents=True, exist_ok=True)
    if not (WEB / "index.html").is_file():
        raise RuntimeError(f"Frontend not installed: {WEB / 'index.html'}")
    preferred = os.environ.pop("TERMGRID_RESTART_PORT", "")
    preferred = int(preferred) if re.fullmatch(r"[0-9]{1,5}", preferred) else None
    deadline = time.monotonic() + profile.startup_timeout
    while True:
        try:
            lock = InstanceLock(profile.lock, {"layoutPath": str(selected.path), "instanceId": state.instance_id})
        except InstanceBusy:
            current = profile.find(deadline=deadline)
            if current is not None:
                print(f"TermGrid profile {profile.name!r} is already running on port {current.port}.")
                return
        else:
            break
    control_path = None
    try:
        migrate_logs(ROOT, profile.name)
        if sys.stdout is None or sys.stderr is None:
            log_path = runtime_log_path(ROOT, "termgrid.log", profile.name)
            stream = open_runtime_log(log_path, encoding="utf-8", buffering=1)
            sys.stdout = sys.stderr = stream
        try:
            if selected.config.startup_cmd:
                startup_events.report('sync', 'started')
                try:
                    selected.check_disk()
                    run_startup_hook(selected.config, ROOT)
                    # The hook may provision workspace folders. Check the same layout again before spawning.
                    verified = LayoutRuntime(selected.path, ROOT)
                    selected.check_disk()
                    selected = verified
                except Exception as exc:
                    prefix = f'startup_cmd timed out after {startup_hook.HOOK_TIMEOUT:g} seconds ('
                    startup_events.report('sync', 'timeout' if str(exc).startswith(prefix) else 'failed')
                    raise
                startup_events.report('sync', 'passed')
            startup_events.report('service', 'started')
        finally:
            startup_events.close()
        for stale in control_files(data):
            stale.unlink(missing_ok=True)
        with claim_port(
            profile.name, selected.path, fixed=selected.config.port,
            minimum=defaults["min_port"], maximum=defaults["max_port"], preferred=preferred,
        ) as endpoint:
            state.port = endpoint.getsockname()[1]
            # Windows Proactor can fail to detach a reset socket. Keep the bounded Selector shutdown.
            server = uvicorn.Server(uvicorn.Config(
                app, host="127.0.0.1", port=state.port, proxy_headers=False, access_log=False,
                loop="asyncio:SelectorEventLoop" if os.name == "nt" else "auto",
                timeout_graceful_shutdown=5,
            ))

            def shut_down():
                server.should_exit = True

            state.shutdown = shut_down
            state.control_token = secrets.token_urlsafe(32)
            control_path = data / f".termgrid-control-{state.port}.json"
            write_text(control_path, json.dumps({"token": state.control_token, "layoutPath": str(selected.path),
                                                 "instanceId": state.instance_id, "port": state.port}))
            state.selected_layout = selected
            server.run(sockets=[endpoint])
            if not server.started:
                raise RuntimeError(f"TermGrid server failed to start on port {state.port}")
    finally:
        try:
            if control_path is not None:
                control_path.unlink(missing_ok=True)
        finally:
            state.selected_layout = None
            state.shutdown = None
            state.control_token = None
            state.port = None
            lock.close()


if __name__ == "__main__":
    main()
