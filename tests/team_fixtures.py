"""Publish disposable runtime fixtures through the shared profile store."""

from backend.team_edits import review_profile
from backend.team_profiles import preview, stage_profile
from backend.team_store import TeamService


def create_team(store, directory, name, revision):
    folder, files, members = preview(store, directory, name)
    saved = TeamService(store).create(directory, revision, lambda _: stage_profile(store, folder, files))
    return saved | {"path": str(folder / "start.jsonc"), "members": members}


def edit_team(store, directory, name, revision, *, confirm=None):
    if confirm is None:
        return review_profile(store, store.snapshot()["directory"], directory, name)
    return TeamService(store).edit(directory, revision, reviewed=(name, confirm))
