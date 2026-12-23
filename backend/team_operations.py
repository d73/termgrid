"""Coordinate team creation, reviewed edits and launch preflight."""

from copy import deepcopy

from backend import team_profiles
from backend.layout_config import load_layout
from backend.organization import TeamConflict
from backend.team_activation import check_sessions, validate_profile
from backend.team_config import name_key, profile_name
from backend.team_edits import publish_edits, review_profile
from backend.team_import import verify_import
from backend.team_profiles import CompiledTeamProfile, preview, stage_profile
from backend.team_store import TeamService


def manage_team(store, body, *, edited=None, renames=None):
    """Rename or remove a team from saved data or a reviewed edit in one transaction."""
    snapshot = store.snapshot()
    if snapshot["revision"] != body.get("revision"):
        raise TeamConflict("The directory changed. Refresh Team Builder before continuing.")
    directory = deepcopy(edited) if edited is not None else snapshot["directory"]
    teams = directory["teams"]
    name, action, revision = body.get("team"), body.get("action"), body.get("revision")
    if not isinstance(name, str) or name not in teams:
        raise ValueError("Select a saved team.")
    target = None
    if action == "rename":
        target = body.get("newName")
        if not isinstance(target, str) or not target.strip():
            raise ValueError("Enter a team name.")
        if any(name_key(other) == name_key(target) for other in teams):
            raise TeamConflict("Choose a distinct team name. Capitalization alone cannot change the profile folder.")
        teams[target] = teams[name]
        teams[target].setdefault("profileId", profile_name(name))
    elif action != "delete":
        raise ValueError("Choose rename or delete.")
    del teams[name]
    for project in directory.get("projects", [])[:]:
        links = project["teams"]
        if name in links:
            if target:
                links[links.index(name)] = target
            else:
                links.remove(name)
                if not links:
                    directory["projects"].remove(project)

    def check(organization, proposed, activation):
        if edited is not None:
            organization.check_change(edited, activation, renames=renames)
            if renames:
                check_sessions(store, renames.values())
        if activation["recoveryRequired"] or name in activation.get("activeTeams", [activation["activeTeam"]]):
            raise TeamConflict("Verify the team has stopped before renaming or deleting it.")
        check_sessions(store, organization.team(name).members)

    def publish(before, candidate, changed):
        return publish_edits(store, before, candidate, revision, changed, None, None, removed=name)

    return TeamService(store).transaction.commit(directory, revision, check, publish)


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


def edit_team(store, directory, name, revision, *, confirm=None, new_name=None, renames=None):
    store.preview(directory, renames=renames)
    renames = renames or {}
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
    if not renames.keys() <= old["teams"][name]["members"].keys():
        raise TeamConflict("Only rename members of this team.")
    renamed = {target: source for source, target in renames.items()}
    for agent, settings in directory["agents"].items():
        previous = old["agents"].get(renamed.get(agent, agent), {})
        if agent not in team["members"] and previous != settings:
            raise ValueError("Only edit members of this team.")
        if not previous and settings.get("status", "active") != "active":
            raise ValueError("Only saved members can take leave or return to work.")
    if confirm is None or new_name is not None:
        review = review_profile(store, old, directory, name)
        if renames:
            review["renames"] = renames
        if new_name is not None:
            review["newName"] = new_name
        if confirm is None:
            return review
        if confirm != review:
            raise TeamConflict("The edit changed. Review it again.")
        result = manage_team(store, dict(team=name, action="rename", newName=new_name, revision=revision),
                             edited=directory, renames=renames)
        return result | {"path": str(store.profile_folder(new_name) / "start.jsonc")}
    if renames:
        if not isinstance(confirm, dict) or confirm.get("renames") != renames:
            raise TeamConflict("Agent names changed. Review the edit again.")
        confirm = {k: v for k, v in confirm.items() if k != "renames"}
    result = TeamService(store).edit(directory, revision, reviewed=(name, confirm), renames=renames)
    return result | {"path": str(store.profile_folder(name) / "start.jsonc")}
