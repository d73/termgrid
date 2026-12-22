"""Reconcile live panes with a layout's pane definitions."""

import asyncio

from backend.app_state import AppState
from backend.layout_runtime import LayoutConflict
from backend.pane_start import close_pane_bridge
from backend.panes import Pane
from backend.paths import managed_team


def pane_busy(pane):
    return pane.status == "starting" or pane.action_gate.locked() or pane.input_gate.locked()


def pane_running(pane):
    return pane.process is not None and pane.process.isalive()


async def prune_unplaced_panes(state: AppState, runtime):
    placed = {definition["id"] for definition in runtime.config.panes}
    for pane_id in state.panes.keys() - placed:
        pane = state.panes.get(pane_id)
        if pane is None or pane_busy(pane) or pane_running(pane):
            continue
        async with pane.action_gate:
            await close_pane_bridge(pane)
            state.panes.pop(pane_id, None)


def check_process_changes(state: AppState, candidate):
    definitions = {definition["id"]: definition for definition in candidate.panes}
    unplaced = 0
    for pane_id, pane in state.panes.items():
        definition = definitions.get(pane_id)
        if definition is None:
            unplaced += pane_running(pane) or pane_busy(pane)
        elif definition != pane.definition and pane_busy(pane):
            raise LayoutConflict(
                f"Wait until {pane.definition['title']} finishes its current action before editing it."
            )
    if len(definitions) + unplaced > 32:
        raise ValueError("The 32-pane limit includes running panes in closed workspaces")


def create_runtime_pane(state: AppState, runtime, definition):
    pane = Pane(definition, asyncio.get_running_loop(), instance_id=state.instance_id,
                parser_diagnostics=state.parser_diagnostics, team_root=runtime.root)
    pane.project = runtime.project
    pane.managed_team = managed_team(runtime.root, runtime.path)
    return pane


def sync_panes(state: AppState, runtime):
    definitions = {definition["id"]: definition for definition in runtime.config.panes}
    for pane_id in state.panes.keys() - definitions.keys():
        pane = state.panes[pane_id]
        if not pane_busy(pane) and not pane_running(pane) and pane.bridge is None:
            del state.panes[pane_id]
    for pane_id, definition in definitions.items():
        pane = state.panes.get(pane_id)
        if pane is None:
            state.panes[pane_id] = create_runtime_pane(state, runtime, definition)
        else:
            pane.definition = definition
