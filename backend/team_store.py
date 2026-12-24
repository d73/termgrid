"""Revision-checked directory persistence and coordinated profile publication."""

import json
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path

from backend.deleted_profiles import purge_deleted
from backend.instance_lock import InstanceBusy, InstanceLock, locked, lock_owner
from backend.jsonc import Document, patch
from backend.organization import Organization, TeamConflict
from backend.paths import _checked_layout_exists, runtime_dir, team_folder
from backend.state_io import write_bytes
from backend.team_config import (
    EMPTY_DIRECTORY,
    profile_name,
    name_key,
    affected_teams,
    directory_document,
    validate_directory,
)


def check_availability(root, name, generation=None, *, team=None):
    """Apply leave to manual starts, restarts and autostart, including older layouts."""
    store = TeamStore(root)
    activation = store.activation()
    if not store.path.exists() and team is None and generation is None:
        return
    organization = Organization(store.read()[0].root.value)
    owner = next((n for n, roster in organization.teams.items()
                  if (name_key(n) == name_key(team) if team else
                      any(name_key(m) == name_key(name) for m in roster["members"]))), None)
    if owner in activation["recoveryTeams"]:
        raise TeamConflict("Verify the previous team shutdown before starting an agent.")
    active = owner if owner in activation["activeTeams"] else None
    organization.check_available(name, generation, team, active)


class TeamRepository:
    """Read and replace a validated JSONC directory while preserving authored comments."""

    def __init__(self, root):
        self.root = root
        self.path = root / "config" / "teams.jsonc"

    def read(self):
        if not _checked_layout_exists(self.root, self.path):
            return validate_directory(Document(self.path, EMPTY_DIRECTORY)), "new"
        doc = validate_directory(Document(self.path))
        return doc, sha256(doc.source.encode("utf-8")).hexdigest()

    def prepare(self, current, value, revision):
        if revision == "new":
            return directory_document(self.path, value)
        source = patch(current, value)
        candidate = validate_directory(Document(self.path, source))
        if candidate.root.value != value:
            raise TeamConflict("Could not preserve the team document. Reload before saving.")
        return candidate

    def replace(self, document, revision):
        def check_revision():
            if self.read()[1] != revision:
                raise TeamConflict("The team directory changed during save.")

        content = document.source.encode("utf-8")
        write_bytes(self.path, content, before_replace=check_revision, replace=revision != "new")
        return sha256(content).hexdigest()


class TeamTransaction:
    """Hold directory ownership through recovery, staging and the final revision check."""

    def __init__(self, store):
        self.store = store

    @contextmanager
    def locked(self):
        store = self.store
        store.data.mkdir(parents=True, exist_ok=True)
        try:
            lock = InstanceLock(store.data / ".termgrid-directory.lock")
        except InstanceBusy as exc:
            raise TeamConflict("Another team change is in progress. Retry the operation.") from exc
        with closing(lock):
            if (store.root / "data" / store.journal.name).exists():
                raise TeamConflict("Recover the pending team edit with the previous TermGrid version before upgrading.")
            if store.journal.exists():
                from backend.team_edits import recover_edit
                recover_edit(store)
            purge_deleted(store.root)
            yield self

    def commit(self, value, revision, check, publish):
        directory_document(self.store.path, value)
        with self.locked():
            return self._commit_locked(value, revision, check, publish)

    def _commit_locked(self, value, revision, check, publish):
        current, latest = self.store.read()
        if revision != latest:
            raise TeamConflict("The team directory changed. Reload it before saving.")
        before = current.root.value
        check(Organization(before), value, self.store.activation())
        candidate = self.store.repository.prepare(current, value, latest)
        if latest != "new" and candidate.source == current.source:
            return {"revision": latest, "affectedTeams": []}
        changed = affected_teams(before, value)
        with publish(before, candidate, changed):
            saved = self.store.repository.replace(candidate, latest)
        return {"revision": saved, "affectedTeams": changed}


class TeamStore:
    def __init__(self, root, *, layout=None):
        self.layout = layout
        self.root = Path(root).resolve()
        self.repository = TeamRepository(self.root)
        self.path = self.repository.path
        self.data = runtime_dir(self.root)
        self.activation_lock = self.data / ".termgrid-team.lock"
        self.owner = self.data / ".termgrid-active-team.json"
        self.journal = self.data / ".termgrid-team-edit.json"

    def lease_paths(self, name):
        record = self.read()[0].root.value["teams"][name]
        return self._lease_paths(record.get("profileId", profile_name(name)))

    def _lease_paths(self, identity):
        return (self.data / f".termgrid-active-{identity}.json",
                self.data / f".termgrid-{identity}.lock")

    def activation(self):
        # Include the original global marker while older windows finish.
        running, recovery = [], []
        for owner in [self.owner, *sorted(self.data.glob(".termgrid-active-team-*.json"))]:
            try:
                name = json.loads(owner.read_bytes())["team"]
                if not isinstance(name, str) or not name:
                    raise ValueError("Invalid team name")
            except FileNotFoundError:
                continue
            except (ValueError, KeyError, TypeError) as exc:
                raise TeamConflict("Cannot verify the previous team session.") from exc
            lock = owner.with_name(owner.stem.replace("-active-", "-") + ".lock")
            live = locked(lock)
            if live or owner.exists():
                (running if live else recovery).append(name)
        current = running[0] if len(running) == 1 else None
        if self.layout is not None:
            from backend.paths import managed_team
            current = managed_team(self.root, self.layout)
        return {"activeTeam": current if current in running else None,
                "activeTeams": running, "recoveryTeams": recovery, "recoveryRequired": bool(recovery)}

    def transaction(self):
        return TeamTransaction(self).locked()

    def read(self):
        return self.repository.read()

    def repair_abandoned(self, names):
        """Under the directory transaction, recover only a dead service's own lease."""
        import _winapi
        from backend.paths import DATA_LOCK_NAME

        teams = self.read()[0].root.value["teams"]
        for name in names:
            if name not in teams:
                continue
            identity = teams[name].get("profileId", profile_name(name))
            marker, lease = self._lease_paths(identity)
            try:
                owner = lock_owner(lease)
                pid = owner.get("pid")
                if (type(pid) is not int or not 0 < pid < 2**32 or owner.get("team") != name
                        or json.loads(marker.read_bytes()) != {"team": name, "pid": pid}):
                    continue
                if locked(self.data / identity / DATA_LOCK_NAME) or locked(lease):
                    continue
                try:
                    handle = _winapi.OpenProcess(0x100000, False, pid)
                except OSError as exc:
                    if exc.winerror != 87:  # ERROR_INVALID_PARAMETER: PID no longer exists
                        continue
                else:
                    _winapi.CloseHandle(handle)
                    continue
                marker.unlink()
            except (OSError, ValueError):
                continue

    def snapshot(self):
        if self.journal.exists():
            with self.transaction():
                pass
        doc, revision = self.read()
        state = self.activation()
        if state.get("recoveryTeams"):
            try:
                with self.transaction():
                    self.repair_abandoned(state["recoveryTeams"])
                    doc, revision = self.read()
                    state = self.activation()
            except TeamConflict:
                pass  # An enclosing transaction or concurrent edit owns recovery.
        return {"directory": doc.root.value, "revision": revision, **state}

    def preview(self, value, *, renames=None):
        candidate = directory_document(self.path, value)
        current, revision = self.read()
        Organization(current.root.value).check_change(value, self.activation(), renames=renames)
        return {"revision": revision, "affectedTeams": affected_teams(current.root.value, candidate.root.value)}

    def profile_folder(self, name, directory=None):
        if directory is None:
            directory = self.read()[0].root.value
        identity = directory["teams"].get(name, {}).get("profileId", profile_name(name))
        return team_folder(self.root, name, identity)

    def save(self, value, revision):
        return TeamService(self).edit(value, revision)


class TeamService:
    """Select the publication and approval rules for each kind of change."""

    def __init__(self, store):
        self.store = store
        self.transaction = TeamTransaction(store)

    def edit(self, value, revision, *, reviewed=None, renames=None):
        return self._publish_profiles(value, revision, reviewed, None, renames)

    def retire(self, value, revision, name, archive, reviewed):
        return self._publish_profiles(value, revision, reviewed, (name, archive))

    def _publish_profiles(self, value, revision, reviewed, retirement, renames=None):
        from backend.team_edits import publish_edits

        def publish(before, candidate, changed):
            return publish_edits(self.store, before, candidate, revision, changed, reviewed, retirement)

        def check(organization, proposed, activation):
            organization.check_change(proposed, activation, retirement=retirement, renames=renames)
            if renames:
                from backend.team_activation import check_sessions
                check_sessions(self.store, set(renames) | set(renames.values()))

        return self.transaction.commit(value, revision, check, publish)

    def create(self, value, revision, stage):
        def publish(_before, candidate, _changed):
            return stage(candidate)

        return self.transaction.commit(value, revision, Organization.check_change, publish)

    def projects(self, value, revision, stage):
        def publish(before, candidate, changed):
            if changed or before["agents"] != candidate.root.value["agents"]:
                raise TeamConflict("Project changes cannot modify teams or agents.")
            return stage(candidate)

        def check(organization, proposed, activation):
            organization.check_change(proposed, activation, projects=True)

        return self.transaction.commit(value, revision, check, publish)
