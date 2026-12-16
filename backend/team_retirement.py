"""Permanent retirement is the only operation that changes a saved agent name."""

import re
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path

from backend.organization import Organization
from backend.team_activation import check_sessions
from backend.team_config import generation_for
from backend.team_edits import review_profile
from backend.team_folders import folder_review
from backend.team_profiles import LEAD_TEXT, render_member, worker_text
from backend.team_store import TeamConflict


def refresh_handoffs(team, team_name, retiring, reports):
    """Only change known generated handoffs. Identify custom references for human review."""
    mention = re.compile(rf"(?<![\w-]){re.escape(retiring)}(?![\w-])", re.IGNORECASE)
    review = ["Team agreement"] if mention.search(team.get("agreement", "")) else []
    for member, role in team["members"].items():
        text = role.get("instructions", "")
        lost_team = text == LEAD_TEXT and not any(r.get("reportsTo") == member for r in team["members"].values())
        if lost_team or (member in reports and text == worker_text(role["jobTitle"], team_name, retiring)):
            role["instructions"] = worker_text(role["jobTitle"], team_name, role.get("reportsTo"))
        elif mention.search(text):
            review.append(member)
    return review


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
    organization = Organization(directory)
    owner = organization.owner(name)
    if owner and owner == snapshot["activeTeam"]:
        raise TeamConflict(f"Stop {owner} before retiring {name}.")
    team = directory["teams"].get(owner)
    approved = render_member(team, name) if team else None
    archive, reports = organization.retire(name, datetime.now(UTC), approved_text=approved)
    effects = {"agent": name, "revision": revision, "team": owner, "reports": reports, "vacant": False}
    if owner:
        effects["reviewSections"] = refresh_handoffs(team, owner, name, effects["reports"])
        effects["vacant"] = not team["members"]
        effects["profile"] = review_profile(store, old, directory, owner)
    check_sessions(store, [name])
    projects = [Path(item["path"]) for item in old.get("projects", [])]
    effects["folders"] = folder_review(store.root, name, generation, projects=projects)
    if confirm is None:
        return effects
    if typed_name != name:
        raise ValueError("Type the exact agent name to confirm permanent retirement.")
    if confirm != effects:
        raise TeamConflict("The retirement details changed. Review them again.")
    reviewed = (owner, effects["profile"]) if owner else None
    result = store.save(directory, revision, retirement=(name, archive), reviewed=reviewed)
    # Recycling a name always uses fresh paths, even if optional cleanup is interrupted.
    cleanup = []
    if delete_folders:
        cleanup = folder_review(store.root, name, generation, delete=effects["folders"], projects=projects)
    return {"archive": archive, "revision": result["revision"], "cleanup": cleanup}
