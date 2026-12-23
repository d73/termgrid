import json
import os
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from backend.api.dependencies import (
    ServiceState,
    layout_runtime,
    valid_pane_name,
    valid_workspace_id,
)
from backend.api.layout import commit_layout, editor_catalog, editor_pane
from backend.api.theme_packs import theme_router
from backend.layout_config import (
    WORKSPACE_LAYOUT_OPTIONS,
    workspace_layout_option_error,
)
from backend.pane_sync import prune_unplaced_panes
from backend.paths import INSTALL_ROOT, STATIC_ROOT, managed_team
from backend.team_providers import PROVIDERS
from backend.web_workspace import frame_sources

router = APIRouter()


def theme_data_directory():
    return INSTALL_ROOT / "data"


router.include_router(theme_router(theme_data_directory))


@router.get("/")
async def index(request: Request, state: ServiceState):
    if not (STATIC_ROOT / "index.html").is_file():
        raise HTTPException(503, "Frontend not installed")
    sources = frame_sources(state.layout, state.port)
    # The built-in Chatroom can be added after this document loads.
    origins = set(sources.split()) - {"'none'"}
    chat_port = state.layout.chat_port if state.layout else None
    if chat_port and state.port != chat_port:
        origins.add(f"http://127.0.0.1:{chat_port}")
    request.state.frame_sources = " ".join(sorted(origins)) or "'none'"
    return FileResponse(STATIC_ROOT / "index.html")


@router.get("/api/bootstrap")
async def bootstrap(state: ServiceState):
    runtime = layout_runtime(state)
    await prune_unplaced_panes(state, runtime)
    catalog = editor_catalog(runtime)
    return {
        "settings": runtime.settings(),
        "settingsDefaults": runtime.config.settings_defaults,
        "profile": runtime.config.profile,
        "chatPort": runtime.chat_port,
        "managedTeam": managed_team(runtime.root, runtime.path),
        "catalog": catalog,
        "catalogName": runtime.catalog_path.name,
        "revision": runtime.revision,
        "shells": [{"id": recipe["id"], "label": recipe["label"]} for recipe in catalog if recipe["kind"] == "shell"],
        "defaultCwd": str(INSTALL_ROOT.parent),
        "currentCwd": os.getcwd(),
        "providers": [key for key, provider in PROVIDERS.items() if provider.executable()],
        "panes": [editor_pane(state.panes[definition["id"]]) for definition in runtime.config.panes],
        "replayBoundary": True,
        "workspaceInstance": state.workspace.home.instance_id if state.workspace else None,
        "sessionToken": state.token,
        "notice": state.notice,
    }


@router.post("/api/workspace-folders")
def workspace_folders(body: dict):
    value = body.get("path")
    if not isinstance(value, str) or not re.match(r"^[A-Za-z]:[\\/]", value):
        raise HTTPException(400, "Enter a local drive path to browse.")
    path = Path(value)
    try:
        children = sorted((item.name for item in path.iterdir() if item.is_dir()), key=str.casefold)
    except (OSError, ValueError) as exc:
        raise HTTPException(400, "That folder is unavailable.") from exc
    return {"path": str(path), "parent": str(path.parent), "children": children}


@router.get("/api/health")
async def health():
    return {"ok": True, "app": "termgrid"}


@router.get("/api/emergency")
@router.post("/api/emergency")
async def emergency(request: Request, state: ServiceState):
    # Only rooms bound by authenticated local pane bridges, never a caller-supplied port.
    brakes = {}
    for pane in state.panes.values():
        host = getattr(pane.bridge, "host", None)
        if host and host.brake:
            brakes[host.brake.path.stem] = host.brake
    if request.method == "POST":
        body = await request.json()
        action = body.get("action") if isinstance(body, dict) else None
        if action not in ("stop", "resume") or not isinstance(body.get("tokens"), dict):
            raise HTTPException(400, "Invalid emergency action")
        if action == "resume" and not all(isinstance(v, str) or v is None for v in body["tokens"].values()):
            raise HTTPException(400, "Invalid stop identifier")
        if not brakes:
            raise HTTPException(409, "No connected managed agents")
        for key, brake in brakes.items():
            if action == "stop" or body["tokens"].get(key):
                brake.update(action, body["tokens"].get(key))
    return {"tokens": {key: brake.read() for key, brake in brakes.items()}}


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
