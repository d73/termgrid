"""Publish edits to managed profiles with the directory as the commit point."""

import json
import re
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from backend.deleted_profiles import STAMP, move_profile
from backend.organization import TeamConflict
from backend.pane_instructions import digest, regular_file_bytes
from backend.paths import _checked_layout_exists, team_folder
from backend.instance_lock import locked
from backend.state_io import write_bytes
from backend.team_config import affected_teams
from backend.team_profiles import offline_layout, preview, profile_files, stage_profile, verify_files


def _hash(content):
    return None if content is None else digest(content)


def _replace(root, path, expected, content):
    def check():
        _checked_layout_exists(root, path)
        if _hash(regular_file_bytes(path)) != expected:
            raise TeamConflict(f"File changed outside the editor. Review {path} before saving.")

    if content is None:
        check()
        path.unlink()
    else:
        write_bytes(path, content, before_replace=check, replace=expected is not None)


def _read_journal(path):
    """Reject incomplete recovery instructions before modifying any managed file."""
    try:
        record = json.loads(path.read_bytes())
        for key in ("before", "after"):
            if not re.fullmatch(r"[0-9a-f]{64}", record[key]):
                raise ValueError(key)
        if "archive" in record and not isinstance(record["archive"], str):
            raise ValueError("archive")
        if "deletedAt" in record:
            datetime.strptime(record["deletedAt"], STAMP)
            if not isinstance(record["removed"], str) or set(record["changes"]) != {record["removed"]}:
                raise ValueError("deleted profile")
        if not isinstance(record["changes"], dict) or not record["changes"]:
            raise ValueError("changes")
        for changes in record["changes"].values():
            if not isinstance(changes, dict):
                raise ValueError("profile")
            for filename, hashes in changes.items():
                if not re.fullmatch(r"(start\.jsonc|config\.jsonc|member-[1-9][0-9]?\.md)", filename):
                    raise ValueError("filename")
                if not isinstance(hashes, list) or len(hashes) != 2:
                    raise ValueError("hashes")
                for value in hashes:
                    if value is not None and not re.fullmatch(r"[0-9a-f]{64}", value):
                        raise ValueError("hash")
    except (ValueError, TypeError, KeyError, RecursionError) as exc:
        raise TeamConflict("Invalid team recovery journal. Preserve the files and restore a verified backup.") from exc
    return record


def _rename_data(store, old_name, new_name, identity, *, commit):
    """Carry local state with the saved ID. Replay after a committed registry write."""
    source = team_folder(store.root, old_name, identity)
    target = team_folder(store.root, new_name, identity)
    pairs = [(source.parent / "aiChat", target.parent / "aiChat"),
             (source / "rules.txt", target / "rules.txt"),
             (source / "layout-session.json", target / "layout-session.json")]
    for old, new in pairs:
        for path in (old, new):
            _checked_layout_exists(store.root, path / "config/settings.json" if path.name == "aiChat" else path)
        if not old.exists():
            continue
        if new.exists():
            raise TeamConflict(f"Cannot overwrite existing profile data at {new}.")
        if old.name == "aiChat" and any(locked(old / "logs" / lock) for lock in ("server.lock", "launch.lock")):
            raise TeamConflict("Wait for this team's aiChat to shut down before renaming it.")
        if commit:
            old.rename(new)


def recover_edit(store):
    """Called under the directory lock. Regenerate only from the authoritative JSONC."""
    record = _read_journal(store.journal)
    doc, revision = store.read()
    if revision not in (record["before"], record["after"]):
        raise TeamConflict("The directory changed during interrupted team recovery. Check the saved profiles.")
    if "deletedAt" in record:
        if revision == record["before"]:
            name = record["removed"]
            if name not in doc.root.value["teams"]:
                raise TeamConflict("Missing team in deletion recovery.")
            move_profile(store.root, store.profile_folder(name, doc.root.value).parent,
                         record["deletedAt"], restore=True)
        store.journal.unlink()
        return
    identity = None
    if revision == record["after"] and "renamed" in record:
        target = record["renamed"]
        identity = doc.root.value["teams"][target]["profileId"]
        _rename_data(store, record["removed"], target, identity, commit=True)
    repairs = []
    archived = []
    for name, changes in record["changes"].items():
        directory = doc.root.value
        if name in directory["teams"]:
            approved = profile_files(directory, name)
        else:
            archive = directory["agents"].get(record.get("archive"), {})
            retired = archive.get("lastTeam") == name and "archivedTeam" in archive
            if (revision != record["after"] or not (retired or record.get("removed") == name)
                    or Path(name).name != name or name in {".", ".."}):
                raise TeamConflict("Recovery references a missing team.")
            # Directory committed only after all managed files were removed.
            # Never delete files recreated since then.
            archived.append(name)
            continue
        for filename, hashes in changes.items():
            path = store.profile_folder(name) / filename
            _checked_layout_exists(store.root, path)
            current = _hash(regular_file_bytes(path))
            expected = approved.get(filename)
            if current == _hash(expected):
                continue
            if current not in hashes or _hash(expected) not in hashes:
                raise TeamConflict(f"Recovery paused to preserve external changes to {path}.")
            repairs.append((path, current, expected))
    for repair in repairs:
        _replace(store.root, *repair)
    for name in archived:
        _remove_empty_profile(store, team_folder(store.root, name, identity) if identity else store.profile_folder(name))
    store.journal.unlink()


@dataclass(frozen=True)
class FileChange:
    path: Path
    before: str | None
    content: bytes | None

    def hashes(self):
        return [self.before, _hash(self.content)]


def _remove_empty_profile(store, folder):
    _checked_layout_exists(store.root, folder / "start.jsonc")
    with suppress(OSError):  # Keep any non-managed files.
        folder.rmdir()
        folder.parent.rmdir()


def profile_changes(store, old, directory, name, *, deleting=False):
    if name in directory["teams"]:
        folder, updated, _ = preview(store, directory, name)
    else:
        folder, updated = store.profile_folder(name), {}
    original = profile_files(old, name)
    if deleting:
        # A profile may be partially removed or still in a previous installation.
        # Only journal files present now, so rollback cannot recreate missing files.
        original = {filename: data for filename, data in original.items()
                    if _checked_layout_exists(store.root, folder / filename)}
    verify_files(store.root, folder, original)
    changes = []
    for filename in sorted(original.keys() | updated.keys()):
        prior, new = original.get(filename), updated.get(filename)
        if prior == new:
            continue
        path = folder / filename
        if prior is None and regular_file_bytes(path) is not None:
            raise TeamConflict(f"Cannot replace an existing file at {path}.")
        changes.append(FileChange(path, _hash(prior), new))
    return changes


def summary(store, old, directory, name, changes):
    affected = affected_teams(old, directory)
    availability = {}
    team = directory["teams"].get(name, {"members": {}})
    for member in team["members"]:
        status = directory["agents"][member].get("status", "active")
        if status != old["agents"].get(member, {}).get("status", "active"):
            availability[member] = status
    # Bind the review to the exact roster and settings, including members on leave.
    agents = {n: directory["agents"][n] for n in team["members"]}
    fingerprint = digest(json.dumps([team, agents], sort_keys=True).encode())
    return {"affectedTeams": affected, "files": [str(change.path) for change in changes],
            "restart": bool(set(store.activation()["activeTeams"]).intersection(affected)), "availability": availability,
            "fingerprint": fingerprint}


def review_profile(store, old, directory, name):
    return summary(store, old, directory, name, profile_changes(store, old, directory, name))


@contextmanager
def publish_edits(store, old, candidate, revision, affected, reviewed, retirement, *, removed=None):
    """Plan all existing profile edits under the directory lock, then publish one journal."""
    directory = candidate.root.value
    with ExitStack() as stages:
        for name in directory["teams"].keys() - old["teams"].keys():
            if not removed and "imported" in directory["teams"][name]:
                raise TeamConflict("Use Import layout to create a team from a saved layout.")
            folder = store.profile_folder(name, directory)
            files = profile_files(directory, name)
            offline_layout(store, folder, files)
            stages.enter_context(stage_profile(store, folder, files, renaming=bool(removed)))
        with _update_profiles(store, old, candidate, revision, affected, reviewed, retirement, removed):
            yield


@contextmanager
def _update_profiles(store, old, candidate, revision, affected, reviewed, retirement, removed):
    directory = candidate.root.value
    writes = []
    changes = {}
    added = directory["teams"].keys() - old["teams"].keys()
    deleting = removed is not None and not added
    for name in affected:
        if name not in old["teams"]:
            continue
        if name != removed and not retirement and directory["teams"][name].get("imported") != old["teams"][name].get("imported"):
            raise TeamConflict("Keep imported pane mappings and console definitions intact.")
        edits = profile_changes(store, old, directory, name, deleting=deleting and name == removed)
        if reviewed and (name, summary(store, old, directory, name, edits)) != reviewed:
            raise TeamConflict("The effects of this edit changed. Review the updated summary.")
        changes[name] = {edit.path.name: edit.hashes() for edit in edits}
        writes.extend(edits)
    if reviewed and reviewed[0] not in changes:
        raise TeamConflict("The reviewed profile is missing or unchanged. Reopen the team.")
    if not writes and not deleting:
        yield
        return
    record = {"before": revision, "after": digest(candidate.source.encode()), "changes": changes}
    archived = old["teams"].keys() - directory["teams"].keys()
    if removed:
        record["removed"] = removed
        if added:
            target, = added
            identity = directory["teams"][target]["profileId"]
            _rename_data(store, removed, target, identity, commit=False)
            record["renamed"] = target
        else:
            folder = store.profile_folder(removed, old).parent
            if any(locked(folder / "aiChat/logs" / lock) for lock in ("server.lock", "launch.lock")):
                raise TeamConflict("Wait for this team's aiChat to shut down before deleting it.")
            record["deletedAt"] = datetime.now(timezone.utc).strftime(STAMP)
    elif archived:
        record["archive"] = retirement[1]
    write_bytes(store.journal, json.dumps(record).encode(), replace=False)
    try:
        if deleting:
            move_profile(store.root, folder, record["deletedAt"])
        else:
            for edit in writes:
                _replace(store.root, edit.path, edit.before, edit.content)
        yield
    except Exception:
        recover_edit(store)
        raise
    if "renamed" in record:
        _rename_data(store, removed, target, identity, commit=True)
    if not deleting:
        for name in archived:
            _remove_empty_profile(store, store.profile_folder(name, old))
    store.journal.unlink()
