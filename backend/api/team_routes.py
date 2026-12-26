"""Team operations behind TermGrid's local request guard."""

import asyncio
from threading import Event
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request

from backend.api.dependencies import ServiceState, layout_runtime
from backend.chat_preload import preload_interface
from backend.error_report import format_error
from backend.team_catalog import discover
from backend.team_controls import team_action
from backend.team_drafts import draft, review
from backend.team_import import inspect_source, sources
from backend.team_instructions import InstructionGenerator
from backend.team_operations import create_team, edit_team, manage_team
from backend.team_profiles import preview, providers
from backend.team_projects import change_project, list_projects, project_review
from backend.team_providers import EFFORTS
from backend.team_retirement import retire_agent
from backend.team_sessions import transition
from backend.team_store import TeamStore
from backend.team_titles import known_titles, remember_titles

router = APIRouter(prefix="/api/teams")


def open_team_store(root, *, layout=None):
    """Yield the team directory store, reporting its failures as HTTP conflicts or bad requests."""
    try:
        yield TeamStore(root, layout=layout)
    except (RuntimeError, OSError) as exc:
        raise HTTPException(409, format_error(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, format_error(exc)) from exc


def team_store(state: ServiceState):
    runtime = layout_runtime(state)
    yield from open_team_store(runtime.root, layout=runtime.path)


RequestStore = Annotated[TeamStore, Depends(team_store)]


@router.post("/draft-preview", dependencies=[Depends(team_store)])
def review_draft(body: dict):
    return review(body)


@router.post("/draft")
async def generate_draft(store: RequestStore, body: dict, request: Request):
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


@router.get("/status")
def team_status(store: RequestStore):
    return store.activation()


@router.get("")
def get_teams(store: RequestStore, background: BackgroundTasks):
    snapshot = store.snapshot()
    directory = snapshot["directory"]
    generated = {name: InstructionGenerator(directory, name).generated_sections() for name in directory["teams"]}
    background.add_task(preload_interface)
    return snapshot | {"efforts": EFFORTS, "generatedSections": generated, "jobTitles": known_titles(store.data)}


@router.post("/manage")
def manage_profile(store: RequestStore, body: dict):
    return manage_team(store, body)


@router.post("/job-titles")
def add_job_titles(store: RequestStore, body: dict):
    return remember_titles(store.data, body.get("titles"))


@router.post("/validate")
def validate_teams(store: RequestStore, body: dict):
    return store.preview(body.get("directory"))


@router.put("")
def save_teams(store: RequestStore, body: dict):
    return store.save(body.get("directory"), body.get("revision"))


@router.get("/providers")
def provider_status(store: RequestStore, refresh: bool = False):
    return discover(store.root, providers(), refresh=refresh) | {"efforts": EFFORTS}


@router.get("/layouts")
def list_sources(store: RequestStore):
    return sorted(sources(store), key=str.casefold)


@router.post("/import-preview")
def preview_import(store: RequestStore, body: dict):
    return inspect_source(store, body.get("source"))


@router.post("/preview")
def preview_team(store: RequestStore, body: dict):
    store.preview(body.get("directory"), renames=body.get("renames"))
    _, _, members = preview(store, body.get("directory"), body.get("name"))
    return {"members": members}


@router.post("/create")
def create_profile(store: RequestStore, body: dict):
    return create_team(store, body.get("directory"), body.get("name"), body.get("revision"),
                       receipt=body.get("receipt"))


@router.get("/projects")
def projects(store: RequestStore, team: str):
    return list_projects(store, team)


@router.post("/projects")
def update_project(store: RequestStore, body: dict):
    return change_project(store, body)


@router.post("/project-review")
def review_project(store: RequestStore, body: dict):
    return project_review(store, body.get("team"), body.get("path"))


@router.get("/deployment")
async def deployment_status(state: ServiceState):
    deployment = getattr(state.workspace, "deployment", None)
    return deployment.snapshot(state) if deployment else None


@router.post("/transition")
async def transition_team(state: ServiceState, store: RequestStore, body: dict):
    return await transition(state, store, body.get("outgoing"), body.get("incoming"),
                            confirm=body.get("confirm"), project=body.get("project"),
                            chat_first=body.get("chatFirst", True) is True)


@router.post("/edit")
def edit_profile(store: RequestStore, body: dict):
    return edit_team(store, body.get("directory"), body.get("name"), body.get("revision"),
                     new_name=body.get("newName"), renames=body.get("renames"),
                     confirm=body.get("confirm"))


@router.post("/retire")
def retire_member(store: RequestStore, body: dict):
    return retire_agent(store, body.get("name"), body.get("revision"), confirm=body.get("confirm"),
                        typed_name=body.get("typedName"), delete_folders=body.get("deleteFolders", False))


@router.post("/current-action", dependencies=[Depends(team_store)])
async def current_action(state: ServiceState, body: dict):
    return await team_action(state, body)
