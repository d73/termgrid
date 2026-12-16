"""Permanent retirement is the only operation that changes a saved agent name."""

from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic

from backend.instance import live_records
from backend.team_config import generation_for, name_key
from backend.team_edits import save_profile_change
from backend.team_folders import folder_review
from backend.team_profiles import render_member
from backend.team_store import TeamConflict


def archive_name(agents, name, now):
    stem = f"{name}.deleted.{now:%Y%m%dT%H%M%SZ}"
    taken = {name_key(n) for n in agents}
    key = stem
    suffix = 1
    while name_key(key) in taken:
        key = f"{stem}-{suffix}"
        suffix += 1
    return key


def remove_member(team, name):
    order = list(team.get("order", team["members"]))
    ids = team.setdefault("paneIds", {member: f"member-{i}" for i, member in enumerate(order, 1)})
    slot = ids.pop(name)
    team["members"].pop(name)
    team["order"] = [n for n in order if n != name]
    team.get("positions", {}).pop(name, None)
    reports = []
    for member, role in team["members"].items():
        if role.get("reportsTo") == name:
            role["reportsTo"] = None
            reports.append(member)
    if "imported" in team:
        imported = team["imported"]
        binding = imported["panes"].pop(slot, None)
        if binding:
            for pane in imported["panes"].values():
                pane["readyAfter"] = [n for n in pane["readyAfter"] if n != binding["id"]]
            for space in imported["workspaces"]:
                if space.get("maximized") == binding["id"]:
                    space["maximized"] = None
    if not team["members"]:
        team["vacant"] = True
    return reports


def check_sessions(store, name):
    for profile in store.data.iterdir():
        if not profile.is_dir() or profile.resolve() != profile:
            continue
        for instance in live_records(profile, monotonic() + 2):
            sessions = instance.request("team-sessions").get("panes")
            if not isinstance(sessions, list):
                raise TeamConflict("Could not verify running sessions before retirement.")
            if any(name_key(pane["name"]) == name_key(name) and pane["status"] not in {"stopped", "exited"}
                   for pane in sessions):
                raise TeamConflict(f"Stop the running {name} pane before retiring this agent.")


def retire_agent(store, name, revision, *, confirm=None, typed_name=None, delete_folders=False):
    snapshot = store.snapshot()
    if revision != snapshot["revision"] or snapshot["recoveryRequired"]:
        raise TeamConflict("Verify the team state and reopen the directory before retiring an agent.")
    old = snapshot["directory"]
    if (not isinstance(name, str) or name not in old["agents"]
            or old["agents"][name].get("status") == "retired"):
        raise ValueError("Select an active agent or one on leave.")
    if type(delete_folders) is not bool:
        raise ValueError("Choose whether to delete the reviewed folders.")
    directory = deepcopy(old)
    agents = directory["agents"]
    generation = generation_for(agents, name)
    now = datetime.now(UTC)
    archive = archive_name(agents, name, now)
    record = agents.pop(name)
    record.update(originalName=name, retiredAt=now.strftime("%Y-%m-%dT%H:%M:%SZ"), status="retired")
    agents[archive] = record
    owner = next((n for n, t in directory["teams"].items() if name in t["members"]), None)
    effects = {"agent": name, "revision": revision, "team": owner, "reports": [], "vacant": False}
    if owner:
        if owner == snapshot["activeTeam"]:
            raise TeamConflict(f"Stop {owner} before retiring {name}.")
        team = directory["teams"][owner]
        record.update(lastTeam=owner, lastTitle=team["members"][name]["jobTitle"],
                      approvedText=render_member(team, name))
        effects["reports"] = remove_member(team, name)
        effects["vacant"] = not team["members"]
        effects["profile"] = save_profile_change(store, old, directory, owner, revision, confirm=None)
    check_sessions(store, name)
    projects = [Path(item["path"]) for item in old.get("projects", [])]
    effects["folders"] = folder_review(store.root, name, generation, projects=projects)
    if confirm is None:
        return effects
    if typed_name != name:
        raise ValueError("Type the exact agent name to confirm permanent retirement.")
    if confirm != effects:
        raise TeamConflict("The retirement details changed. Review them again.")
    if owner:
        result = save_profile_change(store, old, directory, owner, revision, confirm=effects["profile"],
                                     retirement=(name, archive))
    else:
        result = store.save(directory, revision, retirement=(name, archive))
    # Recycling a name always uses fresh paths, even if optional cleanup is interrupted.
    cleanup = []
    if delete_folders:
        cleanup = folder_review(store.root, name, generation, delete=effects["folders"], projects=projects)
    return {"archive": archive, "revision": result["revision"], "cleanup": cleanup}
