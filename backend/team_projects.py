"""Explicit folder associations and per-launch access. Never change an agent's working directory."""

from contextlib import contextmanager
from pathlib import Path

from backend.organization import Organization
from backend.team_config import project_path
from backend.team_profiles import offline_layout, profile_files
from backend.team_providers import PROVIDERS
from backend.team_store import TeamConflict, TeamService


def folder_id(path):
    if not path.is_dir() or path.resolve(strict=True) != path:
        raise ValueError("Project folder missing or redirected. Locate the original folder or unlink it.")
    info = path.stat()
    return f"{info.st_dev}:{info.st_ino}"


def available(path):
    try:
        folder_id(path)
        return True
    except (OSError, ValueError):
        return False


def list_projects(store, team):
    state = store.snapshot()
    directory = state["directory"]
    if team not in directory["teams"]:
        raise ValueError("Select a saved team.")
    return {"revision": state["revision"], "activeTeam": state["activeTeam"],
            "allOnLeave": not Organization(directory).team(team).active_members(),
            "items": [item | {"available": available(Path(item["path"]))}
                      for item in directory.get("projects", [])]}


def change_project(store, body):
    snapshot = store.snapshot()
    directory = snapshot["directory"]
    team, action = body.get("team"), body.get("action")
    if not isinstance(team, str) or team not in directory["teams"]:
        raise ValueError("Select a saved team.")
    revision = body.get("revision")
    if revision != snapshot["revision"]:
        raise TeamConflict("The directory changed. Reopen Projects to refresh.")
    projects = directory.setdefault("projects", [])
    path = project_path(body.get("path"))
    item = next((p for p in projects if Path(p["path"]) == path), None)
    create = action == "create"
    if action in {"unlink", "locate"}:
        if not item or team not in item["teams"]:
            raise ValueError("Choose a linked folder.")
        if action == "unlink":
            item["teams"].remove(team)
            if not item["teams"]:
                projects.remove(item)
        else:
            if available(path):
                raise TeamConflict("The original folder is available again.")
            path = project_path(body.get("replacement"))
            folder_id(path)
            if any(Path(p["path"]) == path for p in projects):
                raise ValueError("This folder is already listed. Link the existing project instead.")
            item["path"] = str(path)
    elif action in {"link", "create"}:
        if create:
            if body.get("confirmCreate") != str(path):
                raise ValueError("Confirm the exact new folder before creating it.")
            folder_id(path.parent)
            if item or path.exists():
                raise ValueError("Folder already exists or is linked. Open it instead.")
        else:
            folder_id(path)
        if item:
            if team in item["teams"]:
                raise ValueError("This team is already linked to that folder.")
            projects.remove(item)
            item["teams"].append(team)
        else:
            item = {"name": body.get("name") or path.name, "path": str(path), "teams": [team]}
        projects.insert(0, item)
    else:
        raise ValueError("Choose a project action.")

    @contextmanager
    def stage(_candidate):
        if create:
            folder_id(path.parent)
            path.mkdir()
        # Never remove a created directory on a failed save. It may already contain user files.
        if action != "unlink":
            folder_id(path)
        yield

    return TeamService(store).projects(directory, revision, stage)


def project_review(store, team, path):
    state = store.snapshot()
    directory = state["directory"]
    project = next((p for p in directory.get("projects", []) if p["path"] == path and team in p["teams"]), None)
    if project is None:
        raise TeamConflict("Link this project to the team before launching.")
    identity = folder_id(Path(path))
    layout = offline_layout(store, store.profile_folder(team), profile_files(directory, team))
    agents = []
    for pane in layout.panes:
        if pane["kind"] == "shell":
            continue
        cwd = Path(pane["cwd"])
        command = pane["command"]
        extra = [command[i+1] for i, arg in enumerate(command[:-1]) if arg == "--add-dir"]
        if any(Path(path).is_relative_to(base) or base.is_relative_to(path) for base in [cwd, *map(Path, extra)]):
            raise ValueError("Choose a project outside the agent workspaces.")
        agent = directory["agents"][pane["title"]]
        agents.append({"name": pane["title"], "provider": command[2], "cwd": str(cwd), "extra": extra,
                       "ai": agent["ai"], "model": agent.get("model"), "effort": agent.get("effort")})
    if not agents:
        raise ValueError("No active agents. Add or return a member first.")
    return {"team": team, "name": project["name"], "path": path, "identity": identity,
            "revision": state["revision"], "agents": agents}


def verify_project(store, team, review):
    if not isinstance(review, dict) or review != project_review(store, team, review.get("path")):
        raise TeamConflict("Project access changed. Review the folder and team again.")


def project_command(command, project):
    path = project["path"]
    if folder_id(Path(path)) != project["identity"]:
        raise TeamConflict("Project folder changed. Stop the team and review access again.")
    if command[2] not in {provider.wrapper for provider in PROVIDERS.values()}:
        raise ValueError("This provider does not support project folders.")
    return [*command, *([] if "--" in command else ["--"]), "--add-dir", path]
