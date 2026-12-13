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
from graphlib import TopologicalSorter
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.bridge import PaneBridge
from backend.core import Presence, local_headers, token_matches
from backend.diagnostics import PARSER_DIAGNOSTICS_ENV, Diagnostics, ParserDiagnostics
from backend.error_report import format_error
from backend.instance import Profile, control_files
from backend.instance_lock import InstanceBusy, InstanceLock
from backend.layout_config import WORKSPACE_LAYOUT_OPTIONS, workspace_layout_option_error
from backend.layout_runtime import LayoutConflict, LayoutRuntime
from backend.panes import Pane, enqueue_client, starts_automatically
from backend.path_migration import migrate_logs, open_runtime_log
from backend.paths import (
    DIAGNOSTICS_LOG,
    PARSER_DIAGNOSTICS_LOG,
    app_root,
    configured_layout_path,
    profile_data_dir,
    runtime_log_path,
    select_layout,
    static_root,
)
from backend.ports import claim_port
from backend.service_readiness import ServiceUnavailable, wait_for_service
from backend.startup_hook import import_dchatroom_rules, reject_recursive_launch, run_startup_hook
from backend.state_io import write_text
from backend.tickets import Tickets

ROOT = app_root()
DATA = profile_data_dir(ROOT, "default")
WEB = static_root(ROOT, os.environ)
PORT = None
TOKEN = secrets.token_urlsafe(32)
INSTANCE_ID = secrets.token_hex(16)
TICKETS = Tickets()
DIAGNOSTICS = Diagnostics()
PRESENCE = Presence()
PANES = {}
SHUTDOWN = None
CONTROL_TOKEN = None
LAYOUT = None


def layout_runtime():
    if LAYOUT is None:
        raise HTTPException(503, "The selected layout is not loaded")
    return LAYOUT


def valid_pane_name(name):
    return isinstance(name, str) and bool(name.strip()) and len(name) <= 80 and all(ord(c) >= 32 for c in name)


def valid_workspace_id(workspace_id):
    return isinstance(workspace_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,48}", workspace_id)


async def presence_watch():
    if LAYOUT and LAYOUT.config.keep_running_without_browser:
        return
    while True:
        await asyncio.sleep(1)
        if PRESENCE.expired() and SHUTDOWN:
            SHUTDOWN()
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
        raise RuntimeError(f"Working directory does not exist: {Path(cwd).resolve()}")
    if pane.process and pane.process.isalive():
        raise RuntimeError("pane is still running or stopping")
    executable = Path(pane.definition["command"][0])
    if executable.is_absolute() and not executable.is_file():
        raise RuntimeError(f"Executable does not exist: {executable}")
    cancelled = asyncio.Event()
    started = False
    started_process = None
    started_bridge = None

    async def finish_start():
        nonlocal started, started_process, started_bridge
        try:
            await asyncio.wait_for(pane.input_gate.acquire(), 1)
        except TimeoutError as exc:
            raise RuntimeError("pane input is still in progress") from exc
        try:
            if cancelled.is_set():
                return
            if pane.process and pane.process.isalive():
                raise RuntimeError("pane is still running or stopping")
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
async def lifespan(_app):
    global LAYOUT, PRESENCE
    selected = getattr(_app.state, "selected_layout", None)
    LAYOUT = selected or LayoutRuntime(configured_layout_path(), ROOT)
    LAYOUT.check_disk()
    PRESENCE = Presence()
    PANES.clear()
    loop = asyncio.get_running_loop()
    parser = None
    if os.environ.get(PARSER_DIAGNOSTICS_ENV) == "1":
        parser_path = runtime_log_path(ROOT, PARSER_DIAGNOSTICS_LOG, LAYOUT.config.profile)
        parser = ParserDiagnostics(parser_path.parent, ROOT, loop)
    _app.state.parser_diagnostics = parser
    for definition in LAYOUT.config.panes:
        pane = Pane(definition, loop, instance_id=INSTANCE_ID, parser_diagnostics=parser)
        if starts_automatically(definition):
            pane.status = "starting"
        PANES[definition["id"]] = pane
    task = None
    automatic = None
    parser_task = asyncio.create_task(parser.run()) if parser else None
    try:
        automatic = asyncio.create_task(start_automatic(list(PANES.values())))
        task = asyncio.create_task(presence_watch())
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
            for pane in PANES.values():
                if pane.bridge:
                    pane.bridge.request_shutdown()
            for _ in range(20):
                if not any(p.bridge and p.process and p.process.isalive() for p in PANES.values()):
                    break
                await asyncio.sleep(0.1)
            for pane in PANES.values():
                pane.stop(grace=2)
                if pane.bridge:
                    await pane.bridge.close()
            for _ in range(60):
                if not any(p.process and p.process.isalive() for p in PANES.values()):
                    break
                await asyncio.sleep(0.1)
            for pane in PANES.values():
                if pane.reader:
                    await asyncio.to_thread(pane.reader.join, 2)
        finally:
            if parser is not None:
                parser.close()
                await parser_task
            _app.state.parser_diagnostics = None
            LAYOUT = None


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
if WEB.is_dir():
    app.mount("/static", StaticFiles(directory=WEB), name="static")


@app.middleware("http")
async def guard(request, call_next):
    host, origin = request.headers.get("host", ""), request.headers.get("origin")
    if request.client.host not in ("127.0.0.1", "::1") or not local_headers(host, origin, PORT):
        response = JSONResponse({"error": "invalid host or origin"}, status_code=403)
    elif request.url.path.startswith("/api/control/") and not token_matches(
        request.headers.get("x-control-token"), CONTROL_TOKEN
    ):
        response = JSONResponse({"error": "control token required"}, status_code=403)
    elif (
        not request.url.path.startswith("/api/control/")
        and request.method in ("POST", "PUT", "PATCH", "DELETE")
        and (origin is None or not token_matches(request.headers.get("x-termgrid-token"), TOKEN))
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


@app.get("/api/control/status")
async def control_status():
    selected = getattr(app.state, "selected_layout", None)
    return {"service": "termgrid", "managed": SHUTDOWN is not None, "instanceId": INSTANCE_ID,
            "port": PORT, "layoutPath": str(selected.path) if selected else None}


@app.post("/api/diagnostics")
async def report_diagnostic(request: Request):
    log_path = runtime_log_path(ROOT, DIAGNOSTICS_LOG, layout_runtime().config.profile)
    return await DIAGNOSTICS.report(request, log_path.parent, ROOT)


@app.post("/api/control/stop")
async def control_stop(force: bool = False):
    if SHUTDOWN is None:
        raise HTTPException(409, "Not a managed instance")
    if not force and any(p.status == "running" for p in PANES.values()):
        raise HTTPException(409, "Running panes require --force")
    SHUTDOWN()
    return {"ok": True}


def control_pane(pane_id):
    pane = PANES.get(pane_id)
    if pane is None:
        raise HTTPException(404, "Unknown pane")
    if pane.status == "starting" or pane.action_gate.locked():
        raise HTTPException(409, "Another action is in progress for this pane")
    return pane


def session_running(process):
    try:
        return process is not None and process.isalive()
    except (OSError, RuntimeError) as exc:
        raise HTTPException(409, "Cannot verify the pane process") from exc


@app.get("/api/control/panes/{pane_id}")
async def control_pane_session(pane_id: str):
    pane = control_pane(pane_id)
    return {"instanceId": INSTANCE_ID, "paneId": pane_id,
            "sessionGeneration": pane.session_generation, "running": session_running(pane.process)}


async def wait_for_session_exit(process, timeout):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while session_running(process):
        remaining = deadline - loop.time()
        if remaining <= 0:
            return False
        await asyncio.sleep(min(remaining, 0.1))
    return True


@app.post("/api/control/panes/{pane_id}/stop")
async def control_stop_pane_session(pane_id: str, expected: dict):
    if expected.get("instanceId") != INSTANCE_ID:
        raise HTTPException(409, "TermGrid instance changed")
    pane = control_pane(pane_id)
    async with pane.action_gate:
        generation = expected.get("sessionGeneration")
        process, job, bridge = pane.process, pane.job, pane.bridge
        if (PANES.get(pane_id) is not pane or pane.status == "starting" or pane.instance_id != INSTANCE_ID
                or not generation or generation != pane.session_generation or process is None):
            raise HTTPException(409, "Pane session changed or could not be verified")
        if not session_running(process):
            return {"outcome": "already_exited"}
        if job is None:
            raise HTTPException(409, "The pane has no verified process ownership")

        try:
            if bridge:
                bridge.request_shutdown()
                await wait_for_session_exit(process, 2)
            if PANES.get(pane_id) is not pane or pane.process is not process or pane.session_generation != generation:
                raise HTTPException(409, "Pane session changed during stop")
            if session_running(process):
                await asyncio.wait_for(asyncio.to_thread(job.close), timeout=5)
                if not await wait_for_session_exit(process, 5):
                    raise HTTPException(504, "Pane process exit could not be confirmed")
            pane.status = "stopped"
            if bridge:
                await asyncio.wait_for(bridge.close(), timeout=2)
                pane.bridge = None
                pane.bridge_env = {}
        except TimeoutError as exc:
            raise HTTPException(504, "Pane session stop timed out") from exc
        except (OSError, RuntimeError) as exc:
            raise HTTPException(409, "The verified pane session could not be stopped") from exc
        return {"outcome": "stopped"}


@app.get("/")
async def index():
    if not (WEB / "index.html").is_file():
        raise HTTPException(503, "Frontend not installed")
    return FileResponse(WEB / "index.html")


@app.get("/api/bootstrap")
async def bootstrap():
    runtime = layout_runtime()
    await prune_unplaced_panes(runtime)
    catalog = runtime.config.catalog.metadata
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
        "panes": [PANES[definition["id"]].snapshot() for definition in runtime.config.panes],
        "replayBoundary": True,
        "sessionToken": TOKEN,
        "notice": "",
    }


@app.get("/api/health")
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


async def prune_unplaced_panes(runtime):
    placed = {definition["id"] for definition in runtime.config.panes}
    for pane_id in PANES.keys() - placed:
        pane = PANES.get(pane_id)
        if pane is None or pane_busy(pane) or pane_running(pane):
            continue
        async with pane.action_gate:
            if pane.bridge:
                await pane.bridge.close()
                pane.bridge = None
                pane.bridge_env = {}
            PANES.pop(pane_id, None)


def check_process_changes(candidate):
    definitions = {definition["id"]: definition for definition in candidate.panes}
    unplaced = 0
    for pane_id, pane in PANES.items():
        definition = definitions.get(pane_id)
        if definition is None:
            unplaced += pane_running(pane) or pane_busy(pane)
        elif definition != pane.definition and pane_busy(pane):
            raise LayoutConflict(f"Wait until {pane.definition['title']} finishes its current action before editing it.")
    if len(definitions) + unplaced > 32:
        raise ValueError("The 32-pane limit includes running panes in closed workspaces")


def sync_panes(runtime):
    definitions = {definition["id"]: definition for definition in runtime.config.panes}
    for pane_id in PANES.keys() - definitions.keys():
        pane = PANES[pane_id]
        if not pane_busy(pane) and not pane_running(pane) and pane.bridge is None:
            del PANES[pane_id]
    for pane_id, definition in definitions.items():
        pane = PANES.get(pane_id)
        if pane is None:
            PANES[pane_id] = Pane(
                definition, asyncio.get_running_loop(), instance_id=INSTANCE_ID,
                parser_diagnostics=getattr(app.state, "parser_diagnostics", None),
            )
        else:
            pane.definition = definition


def commit_layout(revision, edit):
    runtime = layout_runtime()
    try:
        runtime.check_revision(revision)
        runtime.commit(edit(runtime), validate=check_process_changes)
    except LayoutConflict as exc:
        raise HTTPException(409, {
            "code": "layout_conflict", "message": format_error(exc), "revision": runtime.revision,
        }) from exc
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, format_error("Invalid layout:", exc)) from exc
    except OSError as exc:
        raise HTTPException(409, format_error("Could not save session selection:", exc)) from exc
    sync_panes(runtime)
    return {"settings": runtime.settings(), "revision": runtime.revision}


@app.put("/api/settings")
async def put_settings(body: dict):
    settings = body.get("settings")

    def edit(runtime):
        validate_settings(settings)
        return runtime.settings_update(settings)

    return commit_layout(body.get("revision"), edit)


@app.post("/api/heartbeat")
async def heartbeat(body: dict):
    client = body.get("clientId")
    if not isinstance(client, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", client):
        raise HTTPException(400, "Invalid clientId")
    PRESENCE.heartbeat(client)
    return {"ok": True}


@app.post("/api/ws-ticket")
async def ticket(body: dict):
    if body.get("purpose") == "presence":
        scope = "presence"
    else:
        pane_id = body.get("paneId")
        if pane_id not in PANES:
            raise HTTPException(404, "Unknown pane")
        scope = "pane:" + pane_id
    return {"ticket": TICKETS.issue(scope)}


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


@app.post("/api/panes")
async def create_pane(body: dict):
    workspace_id = body.get("workspaceId")
    if not valid_workspace_id(workspace_id):
        raise HTTPException(400, "Choose a valid workspace")
    pane_id = "pane-" + secrets.token_hex(12)

    def edit(runtime):
        definition = pane_fields(runtime, body) | {"id": pane_id}
        return runtime.pane_add(workspace_id, body.get("workspaceName"), definition)

    updated = commit_layout(body.get("revision"), edit)
    return updated | {"pane": PANES[pane_id].snapshot()}


@app.put("/api/panes/{pane_id}")
async def update_pane(pane_id: str, body: dict):
    def edit(runtime):
        pane = PANES.get(pane_id)
        if pane is None:
            raise HTTPException(404, "Unknown pane")
        return runtime.pane_update(pane.definition, pane_fields(runtime, body, current=pane.definition))

    updated = commit_layout(body.get("revision"), edit)
    return updated | {"pane": PANES[pane_id].snapshot()}


async def wait_for_pane_exit(pane, attempts):
    for _ in range(attempts):
        if not pane.process or not pane.process.isalive():
            break
        await asyncio.sleep(0.1)


@app.post("/api/panes/{pane_id}/{action}")
async def pane_action(pane_id: str, action: str):
    pane = PANES.get(pane_id)
    if not pane or action not in ("start", "stop", "restart"):
        raise HTTPException(404, "Unknown pane or action")
    if action != "stop" and LAYOUT and not any(definition["id"] == pane_id for definition in LAYOUT.config.panes):
        raise HTTPException(404, "This pane is no longer in the layout")
    if pane.status == "starting":
        raise HTTPException(409, "Pane is starting; try again when startup finishes")
    if pane.action_gate.locked():
        raise HTTPException(409, "Another action is in progress for this pane")
    async with pane.action_gate:
        try:
            if action == "start" and pane.process and pane.process.isalive():
                raise RuntimeError("pane is still running or stopping")
            if action in ("stop", "restart"):
                bridge = pane.bridge
                try:
                    if bridge and pane.process and pane.process.isalive():
                        bridge.request_shutdown()
                        await wait_for_pane_exit(pane, 20)
                finally:
                    # Keep the existing five-second budget for forcing process-tree cleanup.
                    pane.stop(grace=3 if bridge else 5)
                    if bridge:
                        pane.bridge = None
                        pane.bridge_env = {}
                        await bridge.close()
            if action == "restart":
                await wait_for_pane_exit(pane, 60)
                if PANES.get(pane_id) is not pane:
                    raise HTTPException(404, "Unknown pane or action")
            if action in ("start", "restart"):
                pane.start_error = None
                requirements = pane.definition.get("requiresServices", [])
                if requirements:
                    results = await asyncio.gather(*(wait_for_service(item) for item in requirements))
                    for error in results:
                        if error:
                            raise ServiceUnavailable(error)
                await start_pane(pane)
        except ServiceUnavailable as exc:
            record_start_failure(pane, exc)
            raise HTTPException(409, format_error("Pane action failed:", exc)) from exc
        except (OSError, RuntimeError, ValueError, ImportError) as exc:
            raise HTTPException(409, format_error("Pane action failed:", exc)) from exc
    return {"pane": pane.snapshot()}


async def authorize_socket(ws, scope):
    host, origin = ws.headers.get("host", ""), ws.headers.get("origin")
    if (
        not ws.client
        or ws.client.host not in ("127.0.0.1", "::1")
        or not origin
        or not local_headers(host, origin, PORT)
        or not TICKETS.consume(ws.query_params.get("ticket", ""), scope)
    ):
        await ws.close(code=1008)
        return False
    await ws.accept()
    PRESENCE.connected(ws)
    return True


@app.websocket("/ws/presence")
async def presence_socket(ws: WebSocket):
    if not await authorize_socket(ws, "presence"):
        return
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        PRESENCE.disconnected(ws)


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


@app.websocket("/ws/term/{pane_id}")
async def terminal_socket(ws: WebSocket, pane_id: str):
    pane = PANES.get(pane_id)
    if not pane or not await authorize_socket(ws, "pane:" + pane_id):
        if not pane:
            await ws.close(code=1008)
        return
    queue = asyncio.Queue(maxsize=512)
    async with pane.input_gate:
        history = tuple(pane.buffer)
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
        PRESENCE.disconnected(ws)
        task.cancel()


def main():
    import sys

    import uvicorn

    global DATA, PORT, SHUTDOWN, CONTROL_TOKEN
    reject_recursive_launch()
    migrate_logs(ROOT)
    selected = LayoutRuntime(select_layout(ROOT, migrate=True), ROOT, allow_missing_workspaces=None)
    profile = Profile.for_launch(ROOT, selected.config)
    DATA = profile.data
    defaults = selected.config._defaults
    DATA.mkdir(parents=True, exist_ok=True)
    if not (WEB / "index.html").is_file():
        raise RuntimeError(f"Frontend not installed: {WEB / 'index.html'}")
    preferred = os.environ.pop("TERMGRID_RESTART_PORT", "")
    preferred = int(preferred) if re.fullmatch(r"[0-9]{1,5}", preferred) else None
    deadline = time.monotonic() + profile.startup_timeout
    while True:
        try:
            lock = InstanceLock(profile.lock, {"layoutPath": str(selected.path), "instanceId": INSTANCE_ID})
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
        if selected.config.startup_cmd:
            selected.check_disk()
            run_startup_hook(selected.config, ROOT)
            # The hook may provision workspace folders. Check the same layout again before spawning.
            verified = LayoutRuntime(selected.path, ROOT)
            selected.check_disk()
            selected = verified
        for stale in control_files(DATA):
            stale.unlink(missing_ok=True)
        with claim_port(
            profile.name, selected.path, fixed=selected.config.port,
            minimum=defaults["min_port"], maximum=defaults["max_port"], preferred=preferred,
        ) as endpoint:
            if selected.config.dchatroom_rules_file is not None:
                selected.check_disk()
                import_dchatroom_rules(selected.config, ROOT)
            PORT = endpoint.getsockname()[1]
            # Windows Proactor can fail to detach a reset socket. Keep the bounded Selector shutdown.
            server = uvicorn.Server(uvicorn.Config(
                app, host="127.0.0.1", port=PORT, proxy_headers=False, access_log=False,
                loop="asyncio:SelectorEventLoop" if os.name == "nt" else "auto",
                timeout_graceful_shutdown=5,
            ))

            def shut_down():
                server.should_exit = True

            SHUTDOWN = shut_down
            CONTROL_TOKEN = secrets.token_urlsafe(32)
            control_path = DATA / f".termgrid-control-{PORT}.json"
            write_text(control_path, json.dumps({"token": CONTROL_TOKEN, "layoutPath": str(selected.path),
                                                 "instanceId": INSTANCE_ID, "port": PORT}))
            app.state.selected_layout = selected
            server.run(sockets=[endpoint])
            if not server.started:
                raise RuntimeError(f"TermGrid server failed to start on port {PORT}")
    finally:
        try:
            if control_path is not None:
                control_path.unlink(missing_ok=True)
        finally:
            app.state.selected_layout = None
            SHUTDOWN = CONTROL_TOKEN = PORT = None
            lock.close()


if __name__ == "__main__":
    main()
