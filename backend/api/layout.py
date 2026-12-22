"""Editor projections of the live layout and the HTTP translation of layout commits."""

from functools import partial

from fastapi import HTTPException

from backend.api.dependencies import layout_runtime
from backend.team_providers import PROVIDERS
from backend.app_state import AppState
from backend.error_report import format_error
from backend.layout_runtime import LayoutConflict
from backend.pane_sync import check_process_changes, sync_panes


def pane_job_titles(runtime):
    titles = {}
    for pane in runtime.config.panes:
        if "job_title" in pane:
            titles.setdefault(pane["template"], set()).add(pane["job_title"])
    return {template: sorted(values, key=lambda value: (value.casefold(), value))
            for template, values in titles.items()}


def editor_catalog(runtime):
    titles = pane_job_titles(runtime)
    return [recipe | {"jobTitles": titles.get(recipe["id"], [])}
            if recipe["kind"] != "shell" and recipe["usesJobTitle"] else recipe
            for recipe in runtime.config.catalog.metadata]


def editor_pane(pane):
    snapshot = pane.snapshot()
    if pane.definition.get("managedAgent"):
        snapshot["provider"] = pane.definition["managedAgent"]
        snapshot.update(PROVIDERS[snapshot["provider"]].display_settings(pane.definition.get("command", [])))
    if "job_title" in pane.definition:
        snapshot["job_title"] = pane.definition["job_title"]
    return snapshot


def commit_layout(state: AppState, revision, edit):
    runtime = layout_runtime(state)
    try:
        runtime.check_revision(revision)
        runtime.commit(edit(runtime), validate=partial(check_process_changes, state))
    except LayoutConflict as exc:
        raise HTTPException(409, {
            "code": "layout_conflict", "message": format_error(exc), "revision": runtime.revision,
        }) from exc
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, format_error("Invalid layout:", exc)) from exc
    except OSError as exc:
        raise HTTPException(409, format_error("Could not save the profile layout:", exc)) from exc
    sync_panes(state, runtime)
    return {"settings": runtime.settings(), "revision": runtime.revision, "catalog": editor_catalog(runtime)}
