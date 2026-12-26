from contextlib import contextmanager
from copy import deepcopy

from backend.team_store import TeamStore
from backend.team_profiles import CompiledTeamProfile, seating
from backend.state_io import write_bytes
from backend.layout_config import load_layout


def rename_spaces(team, changes):
    """Resolve imported labels by stable ID and update references in one pass."""
    imported = team.get("imported", {})
    spaces = imported.get("workspaces", [])
    if not imported and not team.get("positions") and any(old == "AI" for old, _ in changes.values()):
        order = team.get("order", list(team["members"]))
        rects = seating(team, [{"id": member} for member in order])
        team["positions"] = {member: rect | {"workspace": "AI"} for member, rect in rects.items()}
    positions = list(team.get("positions", {}).values())
    positions.extend(shell["position"] for shell in imported.get("shells", []))
    labels = {space["workspace"]: changes[space["id"]] for space in spaces
              if space.get("id") in changes}
    # Generated teams may have only named positions, without imported IDs.
    for old, new in changes.values():
        if old in {p["workspace"] for p in positions} and not any(
                s["workspace"] == old for s in spaces):
            labels[old] = (old, new)
    for item in [*spaces, *positions]:
        if item["workspace"] in labels:
            item["workspace"] = labels[item["workspace"]][1]


@contextmanager
def sync_names(runtime, name, changes):
    if not name or not changes:
        yield
        return
    path = runtime.path
    store = TeamStore(runtime.root)
    with store.transaction():
        current, revision = store.read()
        directory = deepcopy(current.root.value)
        team = directory["teams"].get(name)
        if team is None or store.profile_folder(name, directory) != path.parent:
            yield
            return
        rename_spaces(team, changes)
        if directory == current.root.value:
            yield
            return
        repo = store.repository
        document = repo.prepare(current, directory, revision)
        before = CompiledTeamProfile(current.root.value, name)
        before.verify(store, path.parent)
        after = CompiledTeamProfile(directory, name)
        content = after.files["start.jsonc"]
        if before.files | {"start.jsonc": content} != after.files:
            raise ValueError("A workspace rename cannot change other team files.")
        original, baseline = runtime.layout_bytes, runtime.disk_config
        updated = repo.replace(document, revision)
        try:
            write_bytes(path, content, before_replace=runtime.check_disk)
            runtime.layout_bytes = content
            runtime.disk_config = load_layout(path, root=runtime.root, allow_missing_workspaces=True)
            yield
        except Exception:
            if runtime.layout_bytes == content and path.read_bytes() == content:
                write_bytes(path, original)
            runtime.layout_bytes, runtime.disk_config = original, baseline
            repo.replace(current, updated)
            raise
