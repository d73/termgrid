"""Publish edits to managed profiles with the directory as the commit point."""

import json
import re
from contextlib import contextmanager

from backend.pane_instructions import digest, regular_file_bytes
from backend.paths import _checked_layout_exists
from backend.state_io import write_bytes
from backend.team_config import affected_teams, directory_document
from backend.team_profiles import preview, profile_files, verify_files
from backend.team_store import TeamConflict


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


def recover_edit(store):
    """Called under the directory lock. Regenerate only from the authoritative JSONC."""
    record = json.loads(store.journal.read_bytes())
    doc, revision = store.read()
    if revision not in (record["before"], record["after"]):
        raise TeamConflict("The directory changed during interrupted team recovery. Check the saved profiles.")
    for name, changes in record["changes"].items():
        if name not in doc.root.value["teams"]:
            raise TeamConflict("Recovery references a missing team.")
        approved = profile_files(doc.root.value, name)
        for filename, hashes in changes.items():
            if not re.fullmatch(r"(start\.jsonc|config\.jsonc|member-[1-9][0-9]?\.md)", filename):
                raise TeamConflict("Unexpected recovery filename.")
            path = store.path.parent / "teams" / name / filename
            _checked_layout_exists(store.root, path)
            current = _hash(regular_file_bytes(path))
            expected = approved.get(filename)
            if current == _hash(expected):
                continue
            if current not in hashes or _hash(expected) not in hashes:
                raise TeamConflict(f"Recovery paused to preserve external changes to {path}.")
            _replace(store.root, path, current, expected)
    store.journal.unlink()


def edit_team(store, directory, name, revision, *, confirm=None):
    directory_document(store.path, directory)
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
    availability = {}
    for agent, settings in directory["agents"].items():
        previous = old["agents"].get(agent, {})
        if agent not in team["members"] and previous != settings:
            raise ValueError("Only edit members of this team.")
        if settings.get("status", "active") != previous.get("status", "active"):
            if not previous or settings.get("status") == "retired":
                raise ValueError("Only saved members can take leave or return to work.")
            availability[agent] = settings.get("status", "active")
    store.preview(directory)
    return save_profile_change(store, old, directory, name, revision, confirm=confirm, availability=availability)


def save_profile_change(store, old, directory, name, revision, *, confirm, availability=None, retirement=None):
    affected = affected_teams(old, directory)
    changes = {}
    writes = []
    folder, updated, _ = preview(store, directory, name)
    original = profile_files(old, name)
    verify_files(store.root, folder, original)
    for filename in sorted(original.keys() | updated.keys()):
        prior, new = original.get(filename), updated.get(filename)
        if prior == new:
            continue
        path = folder / filename
        if prior is None and regular_file_bytes(path) is not None:
            raise TeamConflict(f"Cannot replace an existing file at {path}.")
        changes.setdefault(name, {})[filename] = [_hash(prior), _hash(new)]
        writes.append((path, _hash(prior), new))
    summary = {"affectedTeams": affected, "files": [str(path) for path, _, _ in writes],
               "restart": store.activation()["activeTeam"] in affected, "availability": availability or {}}
    if confirm is None:
        return summary
    if confirm != summary:
        raise TeamConflict("The effects of this edit changed. Review the updated summary.")

    @contextmanager
    def publish(candidate):
        if profile_files(candidate.root.value, name) != updated:
            raise TeamConflict("Member order changed. Reopen the team before saving.")
        if (store.activation()["activeTeam"] in affected) != summary["restart"]:
            raise TeamConflict("The active team changed. Review the save again.")
        verify_files(store.root, folder, original)
        record = {"before": revision, "after": digest(candidate.source.encode()), "changes": changes}
        write_bytes(store.journal, json.dumps(record).encode(), replace=False)
        try:
            for path, prior, new in writes:
                _replace(store.root, path, prior, new)
            yield
        except Exception:
            recover_edit(store)
            raise
        store.journal.unlink()

    result = store.save(directory, revision, stage=publish, retirement=retirement)
    return result | {"path": str(store.path.parent / "teams" / name / "start.jsonc")}
