"""Revision-checked team saves. No launch files or live workspaces are written here."""

import json
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path

from backend.instance_lock import InstanceBusy, InstanceLock, locked
from backend.jsonc import Document, patch
from backend.organization import Organization, TeamConflict
from backend.paths import _checked_layout_exists
from backend.state_io import write_bytes
from backend.team_config import (
    EMPTY_DIRECTORY,
    affected_teams,
    directory_document,
    validate_directory,
)


def check_availability(root, name, generation=None, *, team=None):
    """Apply leave to manual starts, restarts and autostart, including older layouts."""
    store = TeamStore(root)
    if not store.path.exists():
        return
    organization = Organization(store.read()[0].root.value)
    organization.check_available(name, generation, team, store.activation()["activeTeam"])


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
        Organization(current.root.value).check_change(value, self.activation())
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
            Organization(before).check_change(value, self.activation(), retirement=retirement, projects=projects)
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
