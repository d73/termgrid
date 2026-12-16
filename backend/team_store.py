"""Revision-checked team saves. No launch files or live workspaces are written here."""

import json
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path

from backend.instance_lock import InstanceBusy, InstanceLock, locked
from backend.jsonc import Document, patch
from backend.paths import _checked_layout_exists
from backend.state_io import write_bytes
from backend.team_config import (
    EMPTY_DIRECTORY,
    affected_teams,
    directory_document,
    generation_for,
    name_key,
    validate_directory,
)


class TeamConflict(RuntimeError):
    pass


def check_availability(root, name, generation=None, *, team=None):
    """Apply leave to manual starts, restarts and autostart, including older layouts."""
    store = TeamStore(root)
    if not store.path.exists():
        return
    directory = store.read()[0].root.value
    agents = directory["agents"]
    active = store.activation()["activeTeam"]
    if team is not None and (not active or name_key(team) != name_key(active)):
        raise TeamConflict("This team is no longer active.")
    if active and team is None:
        members = directory["teams"].get(active, {}).get("members", {})
        if any(name_key(member) == name_key(name) for member in members):
            raise TeamConflict(f"{name} belongs to running team {active}. Stop that team first.")
    if generation != generation_for(agents, name):
        raise TeamConflict(f"{name} has a retired workspace. Launch the current managed team instead.")
    for registered, settings in agents.items():
        if name_key(registered) == name_key(name) and settings.get("status", "active") != "active":
            raise TeamConflict(f"{registered} is unavailable. Check the Teams roster before starting this pane.")


def check_directory_change(before, after, activation, *, retirement=None, projects=False):
    if not projects and before.get("projects", []) != after.get("projects", []):
        raise TeamConflict("Use Projects to change folder links.")
    if activation["recoveryRequired"]:
        raise TeamConflict("Verify the previous team shutdown before editing the directory.")
    active = activation["activeTeam"]
    retiring, archive = retirement or (None, None)
    if retirement:
        original = before["agents"].get(retiring)
        record = after["agents"].get(archive, {})
        if (not original or original.get("status") == "retired" or retiring in after["agents"]
                or archive in before["agents"] or record.get("status") != "retired"
                or record.get("originalName") != retiring):
            raise TeamConflict("Invalid retirement. Reopen the directory.")
    if active in before["teams"]:
        previous = before["teams"][active]["members"]
        remaining = after["teams"].get(active, {}).get("members", {})
        if any(n not in remaining or before["agents"][n].get("status", "active")
               != after["agents"][n].get("status", "active") for n in previous):
            raise TeamConflict(f"Stop {active!r} before removing members or changing employment status.")
    for team, roster in after["teams"].items():
        previous_members = before["teams"].get(team, {}).get("members", {})
        if roster.get("vacant") and not before["teams"].get(team, {}).get("vacant") and not retirement:
            raise TeamConflict("Only retirement can leave a team empty.")
        for name in roster["members"]:
            if name in before["agents"] and name not in previous_members:
                raise TeamConflict(f"{name!r} is already registered. Choose a new name for {team!r}.")
    for name, agent in before["agents"].items():
        if name not in after["agents"] and name != retiring:
            raise TeamConflict(f"Removing a membership must retain {name!r} in the directory.")
        if agent.get("status") == "retired" and agent != after["agents"][name]:
            raise TeamConflict(f"Cannot restore or edit retired agent {name!r}.")
    for name, agent in after["agents"].items():
        previous = before["agents"].get(name, {})
        if name != archive and agent.get("status") == "retired" and previous.get("status") != "retired":
            raise TeamConflict("Retirement requires a separate archive operation.")


def refresh_rosters(before, value):
    """Keep legacy files byte-stable until membership changes, including direct directory saves."""
    teams = value["teams"].copy()
    for name, team in teams.items():
        original = before["teams"].get(name)
        if original and (original.get("includeRoster") or original["members"].keys() != team["members"].keys()):
            teams[name] = team | {"includeRoster": True}
    return value | {"teams": teams}


class TeamStore:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.path = self.root / "config" / "teams.jsonc"
        self.data = self.root / "data"
        self.activation_lock = self.data / ".termgrid-team.lock"
        self.owner = self.data / ".termgrid-active-team.json"
        self.journal = self.data / ".termgrid-team-edit.json"

    def activation(self):
        try:
            name = json.loads(self.owner.read_bytes())["team"]
            if not isinstance(name, str) or not name:
                raise ValueError("Invalid team name")
        except FileNotFoundError:
            return {"activeTeam": None, "recoveryRequired": False}
        except (ValueError, KeyError, TypeError) as exc:
            raise TeamConflict("Cannot verify the previous team session.") from exc
        running = locked(self.activation_lock)
        return {"activeTeam": name if running else None, "recoveryRequired": not running}

    @contextmanager
    def transaction(self):
        self.data.mkdir(exist_ok=True)
        try:
            lock = InstanceLock(self.data / ".termgrid-directory.lock")
        except InstanceBusy as exc:
            raise TeamConflict("Another team change is in progress. Retry the operation.") from exc
        with closing(lock):
            if self.journal.exists():
                from backend.team_edits import recover_edit
                recover_edit(self)
            yield

    def read(self):
        if not _checked_layout_exists(self.root, self.path):
            return validate_directory(Document(self.path, EMPTY_DIRECTORY)), "new"
        doc = validate_directory(Document(self.path))
        return doc, sha256(doc.source.encode("utf-8")).hexdigest()

    def snapshot(self):
        if self.journal.exists():
            with self.transaction():
                pass
        doc, revision = self.read()
        return {"directory": doc.root.value, "revision": revision, **self.activation()}

    def preview(self, value):
        candidate = directory_document(self.path, value)
        current, revision = self.read()
        check_directory_change(current.root.value, value, self.activation())
        return {"revision": revision, "affectedTeams": affected_teams(current.root.value, candidate.root.value)}

    def profile_folder(self, name):
        return self.path.parent / "teams" / name

    def save(self, value, revision, *, stage=None, retirement=None, projects=False, reviewed=None):
        from backend.team_edits import publish_edits

        candidate = directory_document(self.path, value)
        with self.transaction():
            current, latest = self.read()
            if revision != latest:
                raise TeamConflict("The team directory changed. Reload it before saving.")
            before = current.root.value
            refreshed = refresh_rosters(before, value)
            if refreshed != value:
                value = refreshed
                candidate = directory_document(self.path, value)
            changed = affected_teams(before, value)
            check_directory_change(before, value, self.activation(), retirement=retirement, projects=projects)
            if latest != "new":
                source = patch(current, candidate.root.value)
                candidate = validate_directory(Document(self.path, source))
                if candidate.root.value != value:
                    raise TeamConflict("Could not preserve the team document. Reload before saving.")
                if source == current.source:
                    return {"revision": latest, "affectedTeams": []}

            def check_revision():
                if self.read()[1] != latest:
                    raise TeamConflict("The team directory changed during save.")

            content = candidate.source.encode("utf-8")
            publication = (stage(candidate) if stage else
                           publish_edits(self, before, candidate, revision, changed, reviewed, retirement))
            with publication:
                write_bytes(self.path, content, before_replace=check_revision, replace=latest != "new")
            return {"revision": sha256(content).hexdigest(), "affectedTeams": changed}
