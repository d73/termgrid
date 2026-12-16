"""Team operations behind TermGrid's local request guard."""

import asyncio
from contextlib import contextmanager
from threading import Event

from fastapi import APIRouter, HTTPException, Request

from backend.api.dependencies import ServiceState, layout_runtime
from backend.error_report import format_error
from backend.team_activation import managed_team
from backend.team_config import EFFORTS
from backend.team_drafts import draft, review
from backend.team_edits import edit_team
from backend.team_import import inspect_source, sources
from backend.team_profiles import create_team, launch_team, preview, providers
from backend.team_projects import change_project, list_projects, project_review
from backend.team_retirement import retire_agent
from backend.team_sessions import open_manager, running_instance, transition
from backend.team_store import TeamStore

router = APIRouter(prefix="/api/teams")


@contextmanager
def team_store(state):
    try:
        yield TeamStore(layout_runtime(state).root)
    except (RuntimeError, OSError) as exc:
        raise HTTPException(409, format_error(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, format_error(exc)) from exc


@router.post("/draft-preview")
def review_draft(state: ServiceState, body: dict):
    with team_store(state):
        return review(body)


@router.post("/draft")
async def generate_draft(state: ServiceState, body: dict, request: Request):
    with team_store(state) as store:
        cancel = Event()
        task = asyncio.create_task(asyncio.to_thread(draft, store.root, body, cancel))
        try:
            while not task.done():
                if await request.is_disconnected():
                    cancel.set()
                await asyncio.wait({task}, timeout=0.25)
            return await task
        finally:
            cancel.set()


@router.get("")
def get_teams(state: ServiceState):
    with team_store(state) as store:
        current = getattr(layout_runtime(state), "path", None)
        return store.snapshot() | {"localTeam": managed_team(store.root, current) if current else None,
                                   "efforts": EFFORTS}


@router.post("/validate")
def validate_teams(state: ServiceState, body: dict):
    with team_store(state) as store:
        return store.preview(body.get("directory"))


@router.put("")
def save_teams(state: ServiceState, body: dict):
    with team_store(state) as store:
        return store.save(body.get("directory"), body.get("revision"))


@router.get("/providers")
def provider_status():
    return providers()


@router.get("/layouts")
def list_sources(state: ServiceState):
    with team_store(state) as store:
        return sorted(sources(store), key=str.casefold)


@router.post("/import-preview")
def preview_import(state: ServiceState, body: dict):
    with team_store(state) as store:
        return inspect_source(store, body.get("source"))


@router.post("/preview")
def preview_team(state: ServiceState, body: dict):
    with team_store(state) as store:
        store.preview(body.get("directory"))
        _, _, members = preview(store, body.get("directory"), body.get("name"))
        return {"members": members}


@router.post("/create")
def create_profile(state: ServiceState, body: dict):
    with team_store(state) as store:
        return create_team(store, body.get("directory"), body.get("name"), body.get("revision"),
                           receipt=body.get("receipt"))


@router.get("/projects")
def projects(state: ServiceState, team: str):
    with team_store(state) as store:
        return list_projects(store, team)


@router.post("/projects")
def update_project(state: ServiceState, body: dict):
    with team_store(state) as store:
        return change_project(store, body)


@router.post("/project-review")
def review_project(state: ServiceState, body: dict):
    with team_store(state) as store:
        return project_review(store, body.get("team"), body.get("path"))


@router.post("/launch")
def launch_profile(state: ServiceState, body: dict):
    with team_store(state) as store:
        name = body.get("name")
        if isinstance(name, str) and store.activation()["activeTeam"] == name:
            if body.get("project") is not None:
                raise ValueError("Stop this team before selecting a project.")
            return {"port": running_instance(store, name)[1].port}
        return launch_team(store, name, project=body.get("project"))


@router.post("/manager")
def separate_manager(state: ServiceState):
    with team_store(state) as store:
        return open_manager(store)


@router.post("/transition")
def transition_team(state: ServiceState, body: dict):
    with team_store(state) as store:
        return transition(store, body.get("outgoing"), body.get("incoming"),
                          confirm=body.get("confirm"), caller=state.instance_id, project=body.get("project"))


@router.post("/edit")
def edit_profile(state: ServiceState, body: dict):
    with team_store(state) as store:
        return edit_team(store, body.get("directory"), body.get("name"), body.get("revision"),
                         confirm=body.get("confirm"))


@router.post("/retire")
def retire_member(state: ServiceState, body: dict):
    with team_store(state) as store:
        return retire_agent(store, body.get("name"), body.get("revision"), confirm=body.get("confirm"),
                            typed_name=body.get("typedName"), delete_folders=body.get("deleteFolders", False))
