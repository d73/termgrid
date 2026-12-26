"""Review a serial layout switch. The service owns shutdown and subsequent startup."""

import asyncio

from backend.deployment import Deployment, plan
from backend.layout_runtime import LayoutRuntime
from backend.lifecycle import Phase, session_review
from backend.paths import managed_team
from backend.team_operations import preflight_team
from backend.team_store import TeamConflict


def empty_layout(root):
    target = LayoutRuntime(root / "config/default.jsonc", root, restore=False)
    if target.config.panes or target.config.startup_cmd:
        raise TeamConflict("Stopping here requires an empty default layout. Close TermGrid to stop instead.")
    return target


def prepare_layout(store, incoming, project):
    with store.transaction():
        revision = store.read()[1]
        if incoming is None:
            if project is not None:
                raise ValueError("Projects require a team.")
            # Never restore saved panes or execute a default hook when stopping.
            target = empty_layout(store.root)
        else:
            layout = preflight_team(store, incoming, switching=True)
            if project is not None:
                from backend.team_projects import verify_project
                verify_project(store, incoming, project)
            target = LayoutRuntime(layout.path, store.root, allow_missing_workspaces=None)
            target.project = project
        return revision, target


async def transition(state, store, outgoing, incoming, *, confirm=None, project=None, chat_first=True):
    if outgoing == incoming or (incoming is not None and not isinstance(incoming, str)):
        raise ValueError("Select a different team or stop the active team.")
    if outgoing != managed_team(store.root, state.layout.path):
        raise TeamConflict("The active layout changed. Reopen Teams.")
    workspace = getattr(state, "workspace", None)
    if workspace and incoming is None and project is None:
        revision, target = store.read()[1], None
    else:
        revision, target = await asyncio.to_thread(prepare_layout, store, incoming, project)
    # No suspension between checking the reviewed sessions and freezing new starts.
    with store.transaction():
        current = store.activation()
        directory, current_revision = store.read()
        if (state.lifecycle.phase is not Phase.RUNNING or incoming in current["recoveryTeams"]
                or incoming in current["activeTeams"]
                or (outgoing is not None and outgoing not in current["activeTeams"])
                or current_revision != revision):
            raise TeamConflict("The active team or directory changed. Reopen Teams.")
        review = session_review(state)
        summary = {"outgoing": outgoing, "incoming": incoming, "instance": state.instance_id,
                   "directory": revision, "sessions": review, "project": project}
        if incoming and chat_first:
            target.meeting_space = directory.root.value["teams"][incoming].get("meetingSpace") or "aiChat"
            summary["meetingSpace"] = target.meeting_space
        if workspace and incoming:
            summary["deployment"] = plan(target.config, target.meeting_space, outgoing)
        if confirm is None:
            return summary
        if confirm != summary:
            raise TeamConflict("Sessions or settings changed. Review the running team again.")
        if not state.shutdown:
            raise TeamConflict("Start TermGrid with the launcher to switch teams.")
        if any(p.action_gate.locked() for p in state.panes.values()):
            raise TeamConflict("A terminal operation is in progress. Wait and recheck.")
        # Build the incoming tabs before the service starts aiChat. A layout
        # error here leaves the outgoing team connected.
        if incoming:
            target.open_team_workspaces(target.meeting_space)
        if not workspace:
            state.lifecycle.disconnect(state, target)
            return {"disconnecting": True}
        workspace.reserve(state)
        workspace.deployment = Deployment(summary["deployment"], state.instance_id) if incoming else None
    # Never hold the team directory transaction during process startup or shutdown.
    return await workspace.change(target)
