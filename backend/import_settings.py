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


# Room membership, away state, server credentials and execution paths stay local.
CHAT_PREFERENCES = {
    "title", "subtitle", "username", "font", "font_size", "theme_mode", "theme_palette",
    "contrast", "agent_pill_order", "agent_pill_order_names", "agent_colors",
    "agent_colors_revision", "inactive_hours", "history_limit", "history_default_v2",
    "idle_away_minutes", "hidden_controls", "custom_roles", "quota_handoff_grace_minutes",
    "toolbar_order", "ui_prefs", "max_agent_hops", "rules_refresh_interval",
    "channel_sidebar_width",
}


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
    relative = Path("config/teams") / name / "start.jsonc"
    old, new = source / relative, target / relative
    before, after = regular_file_bytes(old), regular_file_bytes(new)
    if before is None or after is None:
        return
    _, profile = load_layout_identity(old)
    if load_layout_identity(new)[1] != profile:
        return
    destination, legacy = session_paths(target, profile)
    if destination.exists() or legacy.exists():
        return
    current, fallback = session_paths(source, profile)
    data = regular_file_bytes(current if current.exists() else fallback)
    record = {}
    if data is not None:
        try:
            saved = json.loads(data)
            if (isinstance(saved, dict) and saved.get("version") == 1
                    and isinstance(saved.get("layout"), str) and Path(saved["layout"]) == old):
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
    output = {"version": 1, "layout": str(new), "layoutHash": sha256(after).hexdigest(),
              "preferences": prefs}
    if record.get("layoutHash") == sha256(before).hexdigest():
        for key in ("activeWorkspaceId", "maximized"):
            if key in record:
                output[key] = record[key]
    if prefs or "activeWorkspaceId" in output or "maximized" in output:
        save(destination, encode(output))


def import_chat(source, target):
    old = source / "config/settings.json"
    new = target / "config/settings.json"
    content = regular_file_bytes(old)
    if content is not None:
        original = regular_file_bytes(new)
        current = json.loads(original) if original is not None else {}
        incoming = json.loads(content)
        merged = current | {k: v for k, v in incoming.items() if k in CHAT_PREFERENCES}
        for key in ("ui_prefs", "agent_colors"):
            if isinstance(current.get(key), dict) and isinstance(incoming.get(key), dict):
                merged[key] = current[key] | incoming[key]
        if merged != current:
            if original is not None:
                backup = new.with_name("settings.json.pre-dtu-import")
                if regular_file_bytes(backup) != original:
                    save(backup, original)
            if regular_file_bytes(new) != original:
                raise RuntimeError("aiChat settings changed during import. Close aiChat and retry.")
            save(new, encode(merged), replace=original is not None)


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
        old_chat, new_chat = source.parent / "aiChat", target.parent / "aiChat"
        for old, new in ((source, target), (old_chat, new_chat)):
            for pack in (old / "data/theme-packs").glob("*.css"):
                copy_missing(pack, new / "data/theme-packs" / pack.name)
        copy_missing(old_chat / "config/hats.json", new_chat / "config/hats.json")
        import_chat(old_chat, new_chat)
        save(marker, b"1\n")
