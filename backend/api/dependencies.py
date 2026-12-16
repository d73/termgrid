import os
import re
from typing import Annotated

from fastapi import Depends, HTTPException
from starlette.requests import HTTPConnection

from backend.app_state import AppState
from backend.paths import app_root, static_root

ROOT = app_root()
WEB = static_root(ROOT, os.environ)


def get_app_state(connection: HTTPConnection) -> AppState:
    return connection.app.state.termgrid


ServiceState = Annotated[AppState, Depends(get_app_state)]


def layout_runtime(state: AppState):
    if state.layout is None:
        raise HTTPException(503, "The selected layout is not loaded")
    return state.layout


def valid_pane_name(name):
    return isinstance(name, str) and bool(name.strip()) and len(name) <= 80 and all(ord(c) >= 32 for c in name)


def valid_workspace_id(workspace_id):
    return isinstance(workspace_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,48}", workspace_id)
