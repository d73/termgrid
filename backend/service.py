"""Termgrid's guarded loopback API and PTY WebSocket transport."""

import asyncio
import contextlib
import json
import logging
import os
import re
import secrets
import shutil
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.bridge import PaneBridge
from backend.core import Presence, local_headers, token_matches
from backend.default_panes import ensure_default_panes, resolve_portable_panes, make_default_panes, portable_default_panes
from backend.panes import AGENT_ROLES, Pane, enqueue_client, starts_automatically
from backend.paths import app_root
from backend.config_defaults import configured_port, load_defaults, profile_defaults, resolve_app_path
from backend.state_io import write_state
from backend.tickets import Tickets

ROOT = app_root()
PROFILE_DEFAULTS = profile_defaults(os.environ.get("TERMGRID_PROFILE", "ai"))
DATA = Path(os.environ.get("TERMGRID_DATA_DIR", resolve_app_path(PROFILE_DEFAULTS['data_dir'], ROOT))).resolve()
WEB = Path(os.environ.get("TERMGRID_STATIC_DIR", Path(__file__).resolve().parent.parent / "static"))
PORT = configured_port()
TOKEN = secrets.token_urlsafe(32)
TICKETS = Tickets()
PRESENCE = Presence()
PANES = {}
SHUTDOWN = None
CONTROL_TOKEN = None
SETTINGS_NOTICE = None
STARTUP_NOTICES = []
DEFAULT_SETTINGS = {"version": 1, "workspaces": [], "activeWorkspaceId": None, **load_defaults()["settings"]}


def settings_load(repair=False):
    global SETTINGS_NOTICE
    path = DATA / "settings.json"
    if not path.exists():
        return dict(DEFAULT_SETTINGS)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ValueError("settings must be an object")
    except (ValueError, UnicodeError) as exc:
        backup = path.with_name(path.name + ".bad")
        SETTINGS_NOTICE = f"Invalid settings in {path}; defaults are in use."
        if repair:
            if backup.exists():
                raise HTTPException(409, f"Invalid settings at {path}; backup already exists at {backup}") from exc
            try:
                os.rename(path, backup)
                SETTINGS_NOTICE = f"Invalid settings were backed up to {backup}; defaults are in use."
            except OSError as move_error:
                raise HTTPException(409, f"Could not back up invalid settings: {move_error}") from move_error
        return dict(DEFAULT_SETTINGS)
    except OSError as exc:
        raise HTTPException(409, f"Settings could not be read: {path} ({exc})") from exc
    if value.get("version", 1) != 1:
        raise HTTPException(409, f"Unsupported settings version in {path}")
    return DEFAULT_SETTINGS | value


def settings_save(value):
    if not isinstance(value, dict) or value.get("version", 1) != 1:
        raise HTTPException(400, "Invalid settings version")
    if len(json.dumps(value)) > 1024 * 1024:
        raise HTTPException(413, "Settings exceed 1 MiB")
    settings_load(repair=True)
    name = None
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=DATA, delete=False) as file:
            name = file.name
            json.dump(value, file)
        os.replace(name, DATA / "settings.json")
    except OSError as exc:
        raise HTTPException(409, f"Could not save settings to {DATA / 'settings.json'}: {exc}") from exc
    finally:
        if name and os.path.exists(name):
            os.unlink(name)


def load_panes():
    path = DATA / "panes.json"
    if not path.is_file():
        return []
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, list) or len(value) > 32:
        raise ValueError("panes.json must be a list of at most 32 panes")
    if getattr(sys, "frozen", False):
        value = resolve_portable_panes(value, ROOT)
    return validate_panes(value)


def prune_deleted_panes():
    inactive = [
        pane_id for pane_id, pane in PANES.items()
        if pane.status in ("stopped", "exited", "failed")
        and not pane.input_gate.locked() and pane.bridge is None
        and (pane.process is None or not pane.process.isalive())
    ]
    if not inactive or not (DATA / "panes.json").is_file():
        return
    try:
        saved_ids = {definition["id"] for definition in load_panes()}
    except (OSError, ValueError, TypeError):
        return
    for pane_id in inactive:
        if pane_id not in saved_ids:
            del PANES[pane_id]


def valid_pane_name(name):
    return isinstance(name, str) and bool(name.strip()) and len(name) <= 80 and all(ord(c) >= 32 for c in name)


def validate_panes(value):
    if not isinstance(value, list) or len(value) > 32:
        raise ValueError("panes.json must be a list of at most 32 panes")
    ids = set()
    for pane in value:
        if not isinstance(pane, dict) or not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", pane.get("id", "")):
            raise ValueError("invalid pane id")
        if pane["id"] in ids:
            raise ValueError("duplicate pane id")
        ids.add(pane["id"])
        if not isinstance(pane.get("title"), str) or not isinstance(pane.get("role"), str):
            raise ValueError("pane title and role must be strings")
        if (
            not isinstance(pane.get("command"), list)
            or not pane["command"]
            or not all(isinstance(x, str) and x for x in pane["command"])
        ):
            raise ValueError("pane command must be a nonempty argument list")
        if not isinstance(pane.get("cwd"), str) or not pane["cwd"]:
            raise ValueError(f"pane {pane['id']} working directory must be a nonempty path")
        if 'deferMissingCwd' in pane and type(pane['deferMissingCwd']) is not bool:
            raise ValueError('deferMissingCwd must be a boolean')
        if "ptyBridge" in pane and type(pane["ptyBridge"]) is not bool:
            raise ValueError("ptyBridge must be a boolean")
        if "autoStart" in pane and type(pane["autoStart"]) is not bool:
            raise ValueError("autoStart must be a boolean")
        if "agentOverrides" in pane:
            overrides = pane["agentOverrides"]
            if (
                pane["role"] not in AGENT_ROLES
                or not isinstance(overrides, dict)
                or overrides.keys() - {"displayName", "cwd", "autoStart"}
                or ("displayName" in overrides and not valid_pane_name(overrides["displayName"]))
                or ("autoStart" in overrides and type(overrides["autoStart"]) is not bool)
            ):
                raise ValueError("invalid agent pane overrides")
        if "elevated" in pane and (type(pane["elevated"]) is not bool or (pane["elevated"] and (pane.get("role") != "shell" or pane.get("other") is True or pane.get("configuredShell") is True or pane.get("shellType") not in ("cmd", "powershell")))):
            raise ValueError("elevated must be a boolean for a terminal shell")
        if "injectDelay" in pane and (
            type(pane["injectDelay"]) not in (int, float) or not 0.5 <= pane["injectDelay"] <= 10
        ):
            raise ValueError("injectDelay must be a number between 0.5 and 10 seconds")
        prepend = pane.get("pathPrepend", [])
        if not isinstance(prepend, list) or any(
            not isinstance(item, str) or not item or "\x00" in item or os.pathsep in item for item in prepend
        ):
            raise ValueError("pathPrepend must be a list of valid paths")
        env = pane.get("env", {})
        if not isinstance(env, dict) or any(
            not isinstance(k, str)
            or not k
            or "=" in k
            or "\x00" in k
            or not isinstance(v, str)
            or "\x00" in v
            or k.upper() in ("TERMGRID_BRIDGE_PORT", "TERMGRID_BRIDGE_TOKEN")
            for k, v in env.items()
        ):
            raise ValueError("invalid pane environment")
    return value


async def presence_watch():
    if (os.environ.get("TERMGRID_PROFILE") == "ai"
            and os.environ.get("TERMGRID_KEEP_RUNNING_WITHOUT_BROWSER") == "1"):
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
    shell_type = pane.definition.get("shellType")
    if pane.definition.get("role") == "shell" and shell_type and not pane.definition.get("configuredShell"):
        shell = next((item for item in available_shells() if item["id"] == shell_type), None)
        if not shell:
            raise RuntimeError("Selected shell is not installed; install it and retry")
        pane.definition["command"][0] = shell["executable"]
    if pane.process and pane.process.isalive():
        raise RuntimeError("pane is still running or stopping")
    command = pane.definition["command"]
    if pane.definition.get('deferMissingCwd') and Path(command[0]).is_absolute() and not Path(command[0]).is_file():
        raise RuntimeError(f"Executable does not exist: {Path(command[0]).resolve()}")
    if pane.definition.get("ptyBridge") and len(command) > 1 and Path(command[1]).name.lower() == "wrapper.py":
        wrapper = Path(command[1])
        for required in (
            Path(command[0]),
            wrapper,
            wrapper.with_name("wrapper_pty.py"),
            wrapper.with_name("pty_bridge.py"),
            wrapper.with_name("pty_activity.py"),
        ):
            if not required.is_file():
                raise RuntimeError(
                    f"Agentchattr bridge prerequisite is missing: {required}. "
                    "Update agentchattr and restart its server."
                )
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
                if pane.definition.get("ptyBridge") is True:
                    if pane.bridge:
                        await pane.bridge.close()
                    pane.bridge = PaneBridge(pane)
                    pane.bridge_env = await pane.bridge.start()
                if cancelled.is_set():
                    return
                await asyncio.to_thread(pane.start, input_gate_held=True)
                started = True
                started_process = pane.process
                started_bridge = pane.bridge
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


async def start_automatic(panes):
    """Start only explicitly enabled panes, in order; keep the app usable on failure."""
    for pane in panes:
        if not starts_automatically(pane.definition):
            continue
        try:
            pane.start_error = None
            await start_pane(pane)
            if pane.definition.get("role") == pane.definition["id"] == "codex" and pane.bridge:
                # The wrapper registers before it connects to the bridge. Codex
                # must claim slot 1 before any of its worker aliases can claim it.
                try:
                    await asyncio.wait_for(pane.bridge.startup_finished.wait(), 45)
                except TimeoutError:
                    logging.getLogger(__name__).warning("Codex did not connect to its bridge; continuing pane startup")
        except Exception as exc:
            pane.status = "failed"
            detail = f"{exc} (pane {pane.definition['id']}; working directory: {pane.definition.get('cwd', 'not specified')})"
            pane.start_error = "".join(c if c.isprintable() else " " for c in detail)
            logging.getLogger(__name__).error("Auto-start failed for pane %s: %s", pane.definition["id"], exc)
        await asyncio.sleep(0.5)


@asynccontextmanager
async def lifespan(_app):
    global PRESENCE
    PRESENCE = Presence()
    PANES.clear()
    STARTUP_NOTICES.clear()
    loop = asyncio.get_running_loop()
    fresh_generic = (os.environ.get("TERMGRID_PROFILE") == "generic"
                     and not (DATA / "panes.json").exists()
                     and not (DATA / "settings.json").exists())
    try:  # noqa: SIM105 -- preserve the explanation of recovery behavior
        settings_load(repair=True)
    except HTTPException:
        pass  # Preserve newer or unrepairable files; later API calls report the error.
    ensure_default_panes(DATA / "panes.json", ROOT, portable=getattr(sys, "frozen", False))
    instance_config = os.environ.get("TERMGRID_INSTANCE_CONFIG")
    configured_ids = ()
    if instance_config and (os.environ.get("TERMGRID_PROFILE") == "ai" or fresh_generic):
        from backend.instance_config import apply_instance_config
        try:
            configured_ids = apply_instance_config(
                Path(instance_config), DATA, ROOT, portable=getattr(sys, "frozen", False)
            )
        except (OSError, ValueError, KeyError, TypeError) as exc:
            logging.getLogger(__name__).error("Configuration was not applied: %s", exc)
            STARTUP_NOTICES.append(f"Configuration was not applied ({Path(instance_config).resolve()}): {exc}")
    for definition in load_panes():
        pane = Pane(definition, loop)
        if starts_automatically(definition):
            pane.status = "starting"
        PANES[definition["id"]] = pane
    task = None
    automatic = None
    try:
        configured = set(configured_ids)
        startup_panes = [PANES[pane_id] for pane_id in configured_ids if pane_id in PANES]
        startup_panes.extend(pane for pane_id, pane in PANES.items() if pane_id not in configured)
        automatic = asyncio.create_task(start_automatic(startup_panes))
        task = asyncio.create_task(presence_watch())
        yield
    finally:
        if automatic:
            automatic.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await automatic
        if task:
            task.cancel()
        # Notify wrapped agents before interrupting or closing their jobs, so
        # they can exit their agent loop and deregister their identities.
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
    return {"service": "termgrid", "managed": SHUTDOWN is not None}


@app.post("/api/control/stop")
async def control_stop(force: bool = False):
    if SHUTDOWN is None:
        raise HTTPException(409, "Not a managed instance")
    if not force and any(p.status == "running" for p in PANES.values()):
        raise HTTPException(409, "Running panes require --force")
    SHUTDOWN()
    return {"ok": True}


@app.get("/")
async def index():
    if not (WEB / "index.html").is_file():
        raise HTTPException(503, "Frontend not installed")
    return FileResponse(WEB / "index.html")


def available_shells():
    """Resolve installed shells at runtime; keep executable paths on the server."""
    shells = []
    cmd = os.environ.get("COMSPEC") or shutil.which("cmd.exe")
    if cmd and Path(cmd).is_file():
        shells.append({"id": "cmd", "label": "Command Prompt", "executable": cmd})
    powershell = shutil.which("pwsh.exe") or shutil.which("powershell.exe")
    if powershell and Path(powershell).is_file():
        shells.append({"id": "powershell", "label": "PowerShell", "executable": powershell})
    return shells


@app.get("/api/bootstrap")
async def bootstrap():
    prune_deleted_panes()
    try:
        settings = settings_load()
        notice = SETTINGS_NOTICE
    except HTTPException as exc:
        settings = dict(DEFAULT_SETTINGS)
        notice = f"{exc.detail}; defaults are in use."
    return {
        "settings": settings,
        "settingsDefaults": load_defaults()["settings"],
        "profile": os.environ.get("TERMGRID_PROFILE", "ai"),
        "shells": [{"id": x["id"], "label": x["label"]} for x in available_shells()],
        "defaultCwd": str(ROOT.parent),
        "currentCwd": os.getcwd(),
        "panes": [p.snapshot() for p in PANES.values()],
        "replayBoundary": True,
        "sessionToken": TOKEN,
        "notice": "\n".join(filter(None, [notice, *STARTUP_NOTICES])),
    }


@app.get("/api/health")
async def health():
    return {"ok": True, "app": "termgrid"}


@app.put("/api/settings")
async def put_settings(body: dict):
    value = body.get("settings")
    settings_save(value)
    return {"settings": value}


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


async def create_shell_pane(body, pane_id=None):
    name, shell_id, cwd, command = (body.get("name"), body.get("shell"), body.get("cwd"), body.get("command", ""))
    auto_start = body.get("autoStart", False)
    other = body.get("other", False)
    elevated = body.get("elevated", False)
    if type(other) is not bool:
        raise HTTPException(400, "Invalid pane type")
    if pane_id is not None and PANES.get(pane_id):
        other = PANES[pane_id].definition.get("other", False)
    if type(elevated) is not bool or (other and elevated):
        raise HTTPException(400, "Invalid administrator setting")
    if other and (shell_id != "cmd" or not isinstance(command, str) or not command.strip()):
        raise HTTPException(400, "Other panes require a startup command and Command Prompt")
    if not valid_pane_name(name):
        raise HTTPException(400, "Enter a pane name of at most 80 characters")
    if not isinstance(cwd, str) or len(cwd) > 4096 or "\x00" in cwd or not Path(cwd).is_dir():
        raise HTTPException(400, "Choose an existing working directory")
    if not isinstance(command, str) or len(command) > 8192 or "\x00" in command:
        raise HTTPException(400, "Invalid startup command")
    if type(auto_start) is not bool:
        raise HTTPException(400, "Invalid auto-start setting")
    if elevated and auto_start:
        raise HTTPException(400, "Administrator panes must be started manually")
    shell = next((item for item in available_shells() if item["id"] == shell_id), None)
    if not shell:
        raise HTTPException(400, "Selected shell is not installed")
    args = [shell["executable"]]
    if shell_id == "cmd":
        # The bootstrap passes the raw command after /s /k so cmd, rather than
        # Python's argv quoting, interprets embedded quotes and shell syntax.
        args += ["/d", "/s", "/q", "/k"]
    else:
        args += ["-NoExit"] + (["-Command", command] if command else [])
    path = DATA / "panes.json"
    try:
        definitions = json.loads(path.read_text(encoding="utf-8"))
        load_panes()
        if pane_id is None and len(definitions) >= 32:
            raise HTTPException(409, "The 32-pane limit has been reached")
        if pane_id is None:
            pane_id = "shell-" + secrets.token_hex(8)
            definition = {"id": pane_id, "role": "shell"}
            definitions.append(definition)
            pane = None
        else:
            pane = PANES.get(pane_id)
            definition = next((item for item in definitions if item.get("id") == pane_id), None)
            if not pane or not definition or definition.get("role") != "shell":
                raise HTTPException(404, "Unknown shell pane")
            if pane.input_gate.locked():
                raise HTTPException(409, "Pane is busy; retry after the current operation")
        definition.update({"title": name.strip(), "command": args, "shellType": shell_id, "elevated": elevated,
                           "startupCommand": command, "cwd": str(Path(cwd).resolve()), "autoStart": auto_start})
        if other:
            definition["other"] = True
        environment = dict(definition.get("env", {}))
        environment.pop("TERMGRID_CMD_RAW", None)
        if shell_id == "cmd" and command:
            environment["TERMGRID_CMD_RAW"] = command
        definition["env"] = environment
        temporary = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=DATA, delete=False) as file:
                temporary = file.name
                json.dump(definitions, file, indent=2)
                file.write("\n")
            os.replace(temporary, path)
        finally:
            if temporary and os.path.exists(temporary):
                os.unlink(temporary)
        if pane is None:
            pane = Pane(definition, asyncio.get_running_loop())
            PANES[pane_id] = pane
        else:
            pane.definition = definition
        return {"pane": pane.snapshot()}
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(409, f"Could not save pane definition: {exc}") from exc


@app.post("/api/panes")
async def create_agent_pane(body: dict):
    if body.get("kind") == "shell":
        return await create_shell_pane(body)
    role, display_name = body.get("role"), body.get("name")
    if role not in AGENT_ROLES:
        raise HTTPException(400, "Choose Claude, Agy or Codex")
    if not isinstance(display_name, str) or not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38}[A-Za-z0-9])?", display_name):
        raise HTTPException(400, "Name must be 1–40 letters or digits with internal hyphens")
    name = display_name.lower()
    if name in ("system", "user"):
        raise HTTPException(400, "That pane name is reserved")
    family = name.rsplit("-", 1)[0] if name.rsplit("-", 1)[-1].isdigit() and "-" in name else name
    own_family = {"claude": "claude", "antigravity": "agy", "codex": "codex"}[role]
    if family in ("claude", "agy", "codex", "gemini", "qwen", "kilo") and family != own_family:
        raise HTTPException(400, "That name belongs to another agent family")
    path = DATA / "panes.json"
    try:
        definitions = json.loads(path.read_text(encoding="utf-8"))
        load_panes()  # Refuse to overwrite an invalid existing configuration.
        if len(definitions) >= 32:
            raise HTTPException(409, "The 32-pane limit has been reached")
        pane_id = "agent-" + name
        for item in definitions:
            command = item.get("command", [])
            if item["id"].lower() == pane_id or (
                "--name" in command and command.index("--name") + 1 < len(command)
                and command[command.index("--name") + 1].lower() == name
            ):
                raise HTTPException(409, "That pane name is already in use")
        templates = portable_default_panes() if getattr(sys, "frozen", False) else make_default_panes(ROOT)
        definition = next(dict(item) for item in templates if item.get("role") == role)
        definition["id"] = pane_id
        definition["title"] = name
        if display_name != name:
            definition["agentOverrides"] = {
                **definition.get("agentOverrides", {}), "displayName": display_name
            }
        command = definition["command"] = list(definition["command"])
        command[command.index("--name") + 1] = name
        command[command.index("--label") + 1] = name
        definitions.append(definition)
        temp_name = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=DATA, delete=False) as file:
                temp_name = file.name
                json.dump(definitions, file, indent=2)
                file.write("\n")
            os.replace(temp_name, path)
        finally:
            if temp_name and os.path.exists(temp_name):
                os.unlink(temp_name)
        resolved = resolve_portable_panes([definition], ROOT)[0] if getattr(sys, "frozen", False) else definition
        pane = Pane(resolved, asyncio.get_running_loop())
        PANES[pane_id] = pane
        return {"pane": pane.snapshot()}
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(409, f"Could not save pane definition: {exc}") from exc


@app.put("/api/panes/{pane_id}")
async def update_shell_pane(pane_id: str, body: dict):
    return await create_shell_pane(body, pane_id)


@app.put("/api/panes/{pane_id}/agent-settings")
async def update_agent_pane(pane_id: str, body: dict):
    pane = PANES.get(pane_id)
    if pane is None or pane.definition["role"] not in AGENT_ROLES:
        raise HTTPException(404, "Unknown agent pane")
    if pane.input_gate.locked():
        raise HTTPException(409, "Pane is busy; retry after the current operation")
    name = body.get("name")
    if not valid_pane_name(name):
        raise HTTPException(400, "Enter a pane name of at most 80 characters")
    current = pane.snapshot()

    path = DATA / "panes.json"
    try:
        definitions = json.loads(path.read_text(encoding="utf-8"))
        load_panes()
        definition = next((item for item in definitions if item["id"] == pane_id), None)
        if definition is None or definition["role"] != pane.definition["role"]:
            raise HTTPException(404, "Unknown agent pane")
        runtime = {**pane.definition}
        runtime.pop("agentOverrides", None)
        overrides = dict(definition.get("agentOverrides", {}))
        overrides.pop("cwd", None)
        overrides.pop("displayName", None)
        if name.strip() != (current.get("agentName") or current["title"]):
            overrides["displayName"] = name.strip()
        if overrides:
            definition["agentOverrides"] = runtime["agentOverrides"] = overrides
        else:
            definition.pop("agentOverrides", None)
        write_state(path, definitions)
        pane.definition = runtime
        return {"pane": pane.snapshot()}
    except (OSError, ValueError) as exc:
        raise HTTPException(409, f"Could not save pane definition: {exc}") from exc


async def wait_for_pane_exit(pane, attempts):
    for _ in range(attempts):
        if not pane.process or not pane.process.isalive():
            break
        await asyncio.sleep(0.1)


@app.post("/api/panes/{pane_id}/{action}")
async def pane_action(pane_id: str, action: str):
    if action in ("start", "restart"):
        prune_deleted_panes()
    pane = PANES.get(pane_id)
    if not pane or action not in ("start", "stop", "restart"):
        raise HTTPException(404, "Unknown pane or action")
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
                prune_deleted_panes()
                if PANES.get(pane_id) is not pane:
                    raise HTTPException(404, "Unknown pane or action")
            if action in ("start", "restart"):
                pane.start_error = None
                await start_pane(pane)
        except (OSError, RuntimeError, ValueError, ImportError) as exc:
            raise HTTPException(409, f"Pane action failed: {exc}") from exc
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
    import socket
    import sys

    import uvicorn

    from backend.instance_lock import InstanceLock

    global SHUTDOWN, CONTROL_TOKEN
    DATA.mkdir(parents=True, exist_ok=True)
    if sys.stdout is None or sys.stderr is None:
        stream = (DATA / "termgrid.log").open("a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = stream
    if not (WEB / "index.html").is_file():
        raise RuntimeError(f"Frontend not installed: {WEB / 'index.html'}")
    # Windows Proactor can fail to detach a reset socket, leaving wait_closed()
    # stuck forever. TermGrid does not use asyncio subprocesses; the selector
    # loop avoids that broken transport. Bound the drain as a further safeguard.
    server = uvicorn.Server(uvicorn.Config(
        app, host="127.0.0.1", port=PORT, proxy_headers=False, access_log=False,
        loop="asyncio:SelectorEventLoop" if os.name == "nt" else "auto",
        timeout_graceful_shutdown=5,
    ))

    def SHUTDOWN():
        return setattr(server, "should_exit", True)

    CONTROL_TOKEN = secrets.token_urlsafe(32)
    control_path = DATA / f".termgrid-control-{PORT}.json"
    owns_control_file = False
    temporary = None
    lock = InstanceLock(DATA / f".termgrid-instance-{PORT}.lock")
    try:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                    probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                probe.bind(("127.0.0.1", PORT))
        except OSError as exc:
            raise RuntimeError(f"Port {PORT} is already in use; no process was stopped") from exc
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=DATA, delete=False) as file:
            temporary = file.name
            json.dump({"token": CONTROL_TOKEN}, file)
        os.replace(temporary, control_path)
        owns_control_file = True
        server.run()
        if not server.started:
            raise RuntimeError(f"TermGrid server failed to start on port {PORT}")
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)
        try:
            if owns_control_file and json.loads(control_path.read_text(encoding="utf-8")).get("token") == CONTROL_TOKEN:
                control_path.unlink()
        except (OSError, ValueError):
            pass
        lock.close()
        CONTROL_TOKEN = None


if __name__ == "__main__":
    main()
