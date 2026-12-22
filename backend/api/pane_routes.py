import secrets

from fastapi import APIRouter, HTTPException

from backend.api.dependencies import ServiceState, valid_pane_name, valid_workspace_id
from backend.api.layout import commit_layout, editor_pane, pane_job_titles
from backend.app_state import AppState
from backend.error_report import format_error
from backend.layout_config import workspace_layout_option_error
from backend.pane_autostart import record_start_failure, start_with_requirements
from backend.lifecycle import Phase
from backend.panes import (
    PaneError,
    PaneNotFound,
    process_running,
    wait_for_process_exit,
)
from backend.paths import managed_team
from backend.team_providers import PROVIDERS
from backend.restart_notice import countdown
from backend.service_readiness import ServiceUnavailable

router = APIRouter()


def pane_fields(runtime, body, *, current=None):
    name = body.get("name", current["title"] if current else None)
    if not valid_pane_name(name):
        raise ValueError("Enter a pane name of at most 80 characters")
    if (not current or name != current["title"]) and any(char.isspace() for char in name):
        raise ValueError("Pane names cannot contain spaces.")
    template = body.get("template", current["template"] if current else None)
    catalog = {recipe["id"]: recipe for recipe in runtime.config.catalog.metadata}
    if not isinstance(template, str) or template not in catalog:
        raise ValueError("Choose a pane recipe from the template catalog")
    recipe = catalog[template]
    if (current and name != current["title"] and recipe["kind"] != "shell"
            and managed_team(runtime.root, runtime.path)):
        raise ValueError("A saved team agent cannot be renamed.")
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
        if "provider" in body:
            key = body["provider"]
            provider = PROVIDERS.get(key) if isinstance(key, str) else None
            executable = provider.executable() if provider else None
            if not executable or definition["template"] != "powershell" or not definition.get("cwd"):
                raise ValueError("Choose an available AI provider and working folder.")
            definition["startupCommand"] = "& '" + executable.replace("'", "''") + "'"
        raw = runtime.pane_add(workspace_id, body.get("workspaceName"), definition)
        if "sidePane" in body:
            if error := workspace_layout_option_error("sidePane", body["sidePane"]):
                raise ValueError(error)
            if workspace_id in runtime.raw_workspaces():
                raise ValueError("Choose a new workspace for a split.")
            raw["workspaces"][-1]["sidePane"] = body["sidePane"]
        return raw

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
    generation = pane.session_generation
    await countdown(state, pane_id, pane.definition["title"])
    if (state.lifecycle.phase is not Phase.RUNNING or state.restarting
            or state.panes.get(pane_id) is not pane or generation != pane.session_generation):
        raise PaneError("Session changed during restart countdown")
    await stop_pane_action(pane)
    await wait_for_process_exit(pane.process, 6)
    if state.lifecycle.phase is not Phase.RUNNING or state.panes.get(pane_id) is not pane:
        raise PaneNotFound("Unknown pane or action")
    await start_with_requirements(pane)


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
