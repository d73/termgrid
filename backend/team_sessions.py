"""Review and stop a specific managed instance before switching teams."""

from contextlib import closing

from backend import control
from backend.instance import Profile
from backend.instance_lock import locked
from backend.layout_config import load_layout
from backend.paths import _checked_layout_exists
from backend.team_profiles import launch_team, preflight_team, profile_name
from backend.team_store import TeamConflict


def running_instance(store, name):
    if store.activation()["activeTeam"] != name or name not in store.read()[0].root.value["teams"]:
        raise TeamConflict("The active team changed. Reopen Teams to refresh.")
    path = store.path.parent / "teams" / name / "start.jsonc"
    profile = Profile(store.root, path, profile_name(name))
    current = profile.find()
    if not current:
        raise TeamConflict(f"Could not verify the running service for {name}. Retry after startup.")
    return profile, current


def transition(store, outgoing, incoming, *, confirm=None, caller=None, project=None):
    if not isinstance(outgoing, str) or outgoing == incoming:
        raise ValueError("Select the active team to stop or a different team to launch.")
    if incoming is not None and not isinstance(incoming, str):
        raise ValueError("Choose a valid team.")
    with store.transaction():
        profile, current = running_instance(store, outgoing)
        if current.instance_id == caller:
            raise TeamConflict("Open team controls in a separate TermGrid instance before stopping this one.")
        if incoming is not None:
            preflight_team(store, incoming)
            if project is not None:
                from backend.team_projects import verify_project
                verify_project(store, incoming, project)
        review = current.request("team-sessions")
        if not review.get("revision") or not isinstance(review.get("panes"), list):
            raise TeamConflict("Could not verify sessions. Reopen Teams and retry.")
        summary = {"outgoing": outgoing, "incoming": incoming, "instance": current.instance_id,
                   "directory": store.read()[1], "sessions": review}
        if project is not None:
            summary["project"] = project
        if confirm is None:
            return summary
        if confirm != summary:
            raise TeamConflict("Sessions or settings changed. Review the running team again.")
        # Keep competing managed services from acquiring ownership during shutdown.
        # The outgoing service verifies its processes and releases its lease independently.
        with closing(control.operation_lock(profile)):
            control.stop_instance(current, force=True, reviewed=review["revision"])
        if store.owner.exists() or locked(store.activation_lock) or locked(profile.lock):
            raise TeamConflict(f"Could not verify all {outgoing} sessions exited. No new team was launched.")
    if incoming is None:
        return {"activeTeam": None}
    try:
        return launch_team(store, incoming, **({"project": project} if project is not None else {}))
    except (OSError, RuntimeError, ValueError) as exc:
        raise TeamConflict(f"{outgoing} stopped. Could not confirm startup of {incoming}. {exc}") from exc


def open_manager(store):
    """The service being stopped cannot verify its own shutdown."""
    path = store.root / "config/default.jsonc"
    if not _checked_layout_exists(store.root, path):
        raise TeamConflict("Open Teams from a separate TermGrid window to manage this session.")
    layout = load_layout(path, root=store.root, offline=True, allow_missing_workspaces=True)
    profile = Profile.for_launch(store.root, layout)
    instance = profile.find()
    if not instance:
        if layout.startup_cmd or layout.panes:
            raise TeamConflict("The default layout starts other processes. Open Teams in a separate running layout.")
        instance = control.start(profile)
    return {"port": instance.port}
