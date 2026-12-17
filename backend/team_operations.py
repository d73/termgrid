"""Coordinate team creation, reviewed edits and launch preflight."""

from backend import team_profiles
from backend.layout_config import load_layout
from backend.organization import TeamConflict
from backend.team_activation import check_sessions, validate_profile
from backend.team_edits import review_profile
from backend.team_import import verify_import
from backend.team_profiles import CompiledTeamProfile, preview, stage_profile
from backend.team_store import TeamService


def create_team(store, directory, name, revision, *, receipt=None):
    folder, files, members = preview(store, directory, name)
    before, current = store.read()
    if current != revision:
        raise TeamConflict("Directory changed. Reload before creating this team.")
    old = before.root.value
    if name in old["teams"] or directory["teams"] != (old["teams"] | {name: directory["teams"][name]}):
        raise TeamConflict("Create one new team without changing other teams.")
    if any(directory["agents"].get(n) != a for n, a in old["agents"].items()):
        raise TeamConflict("Creating a team cannot change existing agents.")

    def publish(candidate):
        verify_import(store, candidate.root.value, name, receipt)
        return stage_profile(store, folder, files)

    result = TeamService(store).create(directory, revision, publish)
    return result | {"path": str(folder / "start.jsonc"), "members": members}


def preflight_team(store, name, *, switching=False):
    directory = store.read()[0].root.value
    profile = CompiledTeamProfile(directory, name)
    folder = store.profile_folder(name)
    active = profile.generator.team.launch_roster()
    # A switch disconnects the local sessions before TeamLease checks again.
    if not switching:
        check_sessions(store, active)
    profile.verify(store, folder)
    available = team_profiles.providers()
    required = {directory["agents"][member]["ai"] for member in active}
    missing = sorted(required - {k for k, v in available.items() if v})
    if missing:
        raise ValueError("Install or add these CLIs to PATH before launching: " + ", ".join(missing))
    layout = load_layout(folder / "start.jsonc", root=store.root)
    validate_profile(store.root, layout, directory=directory)
    # Recheck disk contents after loading the layout, using the same compiled bytes.
    profile.instruction_plan(store, layout)
    return layout


def edit_team(store, directory, name, revision, *, confirm=None):
    store.preview(directory)
    doc, current = store.read()
    if current != revision:
        raise TeamConflict("Directory changed. Reopen the team before editing.")
    old = doc.root.value
    if not isinstance(name, str) or name not in old["teams"] or name not in directory["teams"]:
        raise ValueError("Select a saved team to edit.")
    team = directory["teams"][name]
    if team.get("imported") != old["teams"][name].get("imported"):
        raise TeamConflict("Keep the imported pane mappings and console definitions intact.")
    if directory["teams"] != (old["teams"] | {name: team}):
        raise ValueError("Edit one team at a time.")
    for agent, settings in directory["agents"].items():
        previous = old["agents"].get(agent, {})
        if agent not in team["members"] and previous != settings:
            raise ValueError("Only edit members of this team.")
        if not previous and settings.get("status", "active") != "active":
            raise ValueError("Only saved members can take leave or return to work.")
    if confirm is None:
        return review_profile(store, old, directory, name)
    result = TeamService(store).edit(directory, revision, reviewed=(name, confirm))
    return result | {"path": str(store.profile_folder(name) / "start.jsonc")}
