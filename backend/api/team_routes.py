"""Offline team directory operations behind TermGrid's local request guard."""

from contextlib import contextmanager

from fastapi import APIRouter, HTTPException

from backend.api.dependencies import ServiceState, layout_runtime
from backend.error_report import format_error
from backend.team_store import TeamConflict, TeamStore

router = APIRouter(prefix="/api/teams")


@contextmanager
def team_store(state):
    try:
        yield TeamStore(layout_runtime(state).root)
    except (TeamConflict, OSError) as exc:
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
