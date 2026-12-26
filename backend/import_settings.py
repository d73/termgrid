"""One-time preference import for the bundled launcher. Never copy runtime data."""

import json
from hashlib import sha256
from pathlib import Path

from backend.jsonc import Document
from backend.layout_config import load_layout_identity
from backend.layout_runtime import PREFERENCE_KEYS
from backend.pane_instructions import regular_file_bytes
from backend.paths import profile_data_dir
from backend.state_io import write_bytes
from backend.team_catalog import remember_acp
from backend.team_store import TeamStore


def save(path, content, *, replace=False):
    if path.resolve() != path:
        raise ValueError(f"Cannot import through a filesystem alias: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    write_bytes(path, content, replace=replace)


def encode(record):
    return (json.dumps(record, ensure_ascii=False, indent=2) + "\n").encode()


def session_paths(root, profile):
    key = profile_data_dir(root, profile).name
    return (root / "config/state" / key / "layout-session.json",
            root / "data" / key / "layout-session.json")


def import_session(source, target, name):
    if not name or Path(name).name != name or name in (".", ".."):
        raise ValueError("Expected a profile folder name")
    old = TeamStore(source).profile_folder(name) / "start.jsonc"
    new = TeamStore(target).profile_folder(name) / "start.jsonc"
    if not old.exists():
        old = source / "config/teams" / name / "start.jsonc"
    before, after = regular_file_bytes(old), regular_file_bytes(new)
    if before is None or after is None:
        return
    _, profile = load_layout_identity(old)
    if load_layout_identity(new)[1] != profile:
        return
    destination = new.with_name("layout-session.json")
    if destination.exists():
        return
    current, fallback = session_paths(source, profile)
    local = old.with_name("layout-session.json")
    data = regular_file_bytes(local if local.exists() else current if current.exists() else fallback)
    record = {}
    if data is not None:
        try:
            saved = json.loads(data)
            if (isinstance(saved, dict) and saved.get("version") == 1
                    and isinstance(saved.get("layout"), str) and Path(saved["layout"]) in (old, Path(old.name))):
                record = saved
        except (ValueError, RecursionError):
            pass  # As in LayoutRuntime, ignore a broken optional session.
    # Generated layouts may differ from a previously hand-edited source.
    authored = Document(old).object_value().get("settings", {})
    defaults = Document(new).object_value().get("settings", {})
    prefs = {k: v for k, v in authored.items() if k in PREFERENCE_KEYS and defaults.get(k) != v}
    overrides = record.get("preferences")
    if isinstance(overrides, dict):
        prefs.update({k: v for k, v in overrides.items() if k in PREFERENCE_KEYS})
    output = {"version": 1, "layout": new.name, "layoutHash": sha256(after).hexdigest(),
              "preferences": prefs}
    if record.get("layoutHash") == sha256(before).hexdigest():
        for key in ("activeWorkspaceId", "maximized"):
            if key in record:
                output[key] = record[key]
    if prefs or "activeWorkspaceId" in output or "maximized" in output:
        save(destination, encode(output))


def copy_missing(source, target):
    if not target.exists():
        data = regular_file_bytes(source)
        if data is not None:
            save(target, data)


def import_settings(source, target, names):
    marker = target / "config/state/.standalone-settings-v1"
    for name in names:
        import_session(source, target, name)
    if names and not marker.exists():
        catalog = source / "config/team-providers.jsonc"
        if regular_file_bytes(catalog) is not None:
            for provider, entry in Document(catalog).object_value().items():
                if isinstance(entry, dict) and entry.get("acp") and isinstance(entry.get("models"), list):
                    remember_acp(target, provider, entry["models"])
        library = target / "data/theme-packs"
        if (target.parent / "themes/pre-installed").is_dir():
            library = target.parent / "themes/user-created"
        for pack in (source / "data/theme-packs").glob("*.css"):
            copy_missing(pack, library / pack.name)
        save(marker, b"1\n")
