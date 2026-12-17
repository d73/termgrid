import asyncio
import json
import os
import re

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from backend.api.dependencies import (
    ROOT,
    WEB,
    ServiceState,
    layout_runtime,
    valid_pane_name,
    valid_workspace_id,
)
from backend.api.layout import (
    commit_layout,
    editor_catalog,
    editor_pane,
    prune_unplaced_panes,
)
from backend.chat_workspace import room_origin, room_ready
from backend.layout_config import (
    WORKSPACE_LAYOUT_OPTIONS,
    workspace_layout_option_error,
)
from backend.paths import managed_team

router = APIRouter()


@router.get("/")
async def index(request: Request, state: ServiceState):
    if not (WEB / "index.html").is_file():
        raise HTTPException(503, "Frontend not installed")
    request.state.chat_origin = await asyncio.to_thread(room_origin, state.layout, state.port)
    return FileResponse(WEB / "index.html")


@router.get("/api/chat-workspace")
async def chat_workspace(state: ServiceState):
    origin = await asyncio.to_thread(room_origin, state.layout, state.port)
    if not await room_ready(origin):
        raise HTTPException(503, "aiChat is not ready")
    return {"origin": origin}


@router.get("/api/bootstrap")
async def bootstrap(state: ServiceState):
    runtime = layout_runtime(state)
    await prune_unplaced_panes(state, runtime)
    catalog = editor_catalog(runtime)
    return {
        "settings": runtime.settings(),
        "settingsDefaults": runtime.config.settings_defaults,
        "profile": runtime.config.profile,
        "managedTeam": managed_team(runtime.root, runtime.path),
        "catalog": catalog,
        "catalogName": runtime.catalog_path.name,
        "revision": runtime.revision,
        "shells": [{"id": recipe["id"], "label": recipe["label"]} for recipe in catalog if recipe["kind"] == "shell"],
        "defaultCwd": str(ROOT.parent),
        "currentCwd": os.getcwd(),
        "panes": [editor_pane(state.panes[definition["id"]]) for definition in runtime.config.panes],
        "replayBoundary": True,
        "sessionToken": state.token,
        "notice": state.notice,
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
