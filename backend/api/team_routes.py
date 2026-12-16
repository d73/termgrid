"""Offline team directory operations behind TermGrid's local request guard."""

from contextlib import contextmanager

from fastapi import APIRouter, HTTPException

from backend.api.dependencies import ServiceState, layout_runtime
from backend.error_report import format_error
from backend.team_profiles import create_team, launch_team, preview, providers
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


@router.get("")
def get_teams(state: ServiceState):
    with team_store(state) as store:
        return store.snapshot()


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


@router.post("/preview")
def preview_team(state: ServiceState, body: dict):
    with team_store(state) as store:
        _, _, members = preview(store, body.get("directory"), body.get("name"))
        return {"members": members}


@router.post("/create")
def create_profile(state: ServiceState, body: dict):
    with team_store(state) as store:
        return create_team(store, body.get("directory"), body.get("name"), body.get("revision"))


@router.post("/launch")
def launch_profile(state: ServiceState, body: dict):
    with team_store(state) as store:
        return launch_team(store, body.get("name"))
