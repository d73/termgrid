"""Permanent retirement is the only operation that changes a saved agent name."""

from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path

from backend.organization import Organization
from backend.team_activation import check_sessions
from backend.team_config import generation_for
from backend.team_edits import review_profile
from backend.team_folders import folder_review
from backend.team_instructions import InstructionGenerator
from backend.team_store import TeamConflict, TeamService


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
    if owner and owner in snapshot.get("activeTeams", [snapshot["activeTeam"]]):
        raise TeamConflict(f"Stop {owner} before retiring {name}.")
    team = directory["teams"].get(owner)
    generator = InstructionGenerator(old, owner) if team else None
    approved = generator.render(name) if generator else None
    archive, reports = organization.retire(name, datetime.now(UTC), approved_text=approved)
    effects = {"agent": name, "revision": revision, "team": owner, "reports": reports, "archiveTeam": False}
    if owner:
        effects["archiveTeam"] = owner not in directory["teams"]
        if not effects["archiveTeam"]:
            effects["reviewSections"] = InstructionGenerator.retirement_mentions(team, name)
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
    result = TeamService(store).retire(directory, revision, name, archive, reviewed)
    # Recycling a name always uses fresh paths, even if optional cleanup is interrupted.
    cleanup = []
    if delete_folders:
        cleanup = folder_review(store.root, name, generation, delete=effects["folders"], projects=projects)
    return {"archive": archive, "revision": result["revision"], "cleanup": cleanup}
