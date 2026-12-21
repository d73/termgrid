"""Team operations behind TermGrid's local request guard."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from backend.api.dependencies import ServiceState, layout_runtime
from backend.error_report import format_error
from backend.team_projects import change_project, list_projects, project_review
from backend.team_sessions import transition
from backend.team_store import TeamStore

router = APIRouter(prefix="/api/teams")


def team_store(state: ServiceState):
    try:
        yield TeamStore(layout_runtime(state).root)
    except (RuntimeError, OSError) as exc:
        raise HTTPException(409, format_error(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, format_error(exc)) from exc


RequestStore = Annotated[TeamStore, Depends(team_store)]


@router.get("")
def get_teams(store: RequestStore):
    return store.snapshot()


@router.get("/projects")
def projects(store: RequestStore, team: str):
    return list_projects(store, team)


@router.post("/projects")
def update_project(store: RequestStore, body: dict):
    return change_project(store, body)


@router.post("/project-review")
def review_project(store: RequestStore, body: dict):
    return project_review(store, body.get("team"), body.get("path"))


@router.post("/transition")
async def transition_team(state: ServiceState, store: RequestStore, body: dict):
    return await transition(state, store, body.get("outgoing"), body.get("incoming"),
                            confirm=body.get("confirm"), project=body.get("project"))
