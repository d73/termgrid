"""Read local layouts offline and convert supported recipes to self-contained team data."""

import re
from hashlib import sha256

from backend.config_defaults import load_defaults_document
from backend.config_expansion import environment
from backend.config_fields import Bindings, Field
from backend.jsonc import Document
from backend.layout_config import catalog_selector, layout_fields, load_layout
from backend.paths import _checked_layout_exists
from backend.team_config import directory_document
from backend.team_profiles import offline_layout, profile_files
from backend.team_store import TeamConflict


def sources(store):
    config = store.path.parent
    result = {}
    for base in (config, config / "layouts"):
        if base != config:
            _checked_layout_exists(store.root, base / "start.jsonc")
            if not base.exists():
                continue
        for folder in base.iterdir():
            if folder.name.lower() in {"teams", "layouts"} or not folder.is_dir():
                continue
            path = folder / "start.jsonc"
            try:
                if _checked_layout_exists(store.root, path):
                    result[path.relative_to(config).as_posix()] = path
            except ValueError:
                continue
    return result


def read_source(store, source):
    paths = sources(store)
    if not isinstance(source, str) or source not in paths:
        raise ValueError("Select a local start.jsonc from the import list.")
    path = paths[source]
    doc = Document(path)
    fields, variables = layout_fields(Field(doc, doc.root))
    selector = catalog_selector(fields, Bindings(store.root, environment(), variables))
    catalog = path.with_name("config.jsonc")
    if (not selector or path.parent / selector.text() != catalog
            or not _checked_layout_exists(store.root, catalog)):
        raise ValueError(f"{path}: import requires config_file pointing to the adjacent config.jsonc.")
    defaults = load_defaults_document(store.root)
    layout = load_layout(path, root=store.root, source=doc.source, defaults=defaults,
                         allow_missing_workspaces=True, offline=True)
    if layout.port is not None or layout.keep_running_without_browser:
        raise ValueError(f"{path}: port and keep_running_without_browser overrides are unsupported.")
    return layout


def agent_settings(pane, kind):
    providers = {"claude_wrapper": "claude", "antigravity_wrapper": "agy",
                 "codex_leader": "codex", "codex_worker": "codex", "codex_wrapper": "codex"}
    if kind not in providers or not pane.get("job_title"):
        raise ValueError(f"{pane['title']}: unsupported template_type or missing job_title.")
    settings = {"ai": providers[kind]}
    command = pane["command"]
    args = command[command.index("--") + 1:] if "--" in command else []
    if kind in ("codex_leader", "codex_worker"):
        args = args[4:]  # Stock flags and scratch directory are verified by the round trip.
    while args:
        if len(args) < 2:
            raise ValueError(f"{pane['title']}: incomplete argsAppend.")
        flag, value, *args = args
        if flag == "--model":
            settings["model"] = value
        elif flag == "--effort":
            settings["effort"] = value
        elif flag == "--config" and (match := re.fullmatch(r'model_reasoning_effort="([a-z]+)"', value)):
            settings["effort"] = match[1]
        else:
            raise ValueError(f"{pane['title']}: unsupported argsAppend flag {flag!r}.")
    return settings


def check_conversion(original, converted):
    if original.settings != converted.settings:
        raise ValueError("Unsupported workspace geometry, activeWorkspace or settings.")
    for before, after in zip(original.panes, converted.panes, strict=True):
        for key in (before.keys() | after.keys()) - {"template"}:
            if before.get(key) != after.get(key):
                raise ValueError(f"{before['title']}: import cannot reproduce {key}. Source left unchanged.")


def inspect_source(store, source):
    layout = read_source(store, source)
    catalog = layout.catalog.location.value
    for key in catalog.keys() - {"extends", "pane_templates"}:
        raise ValueError(f"{layout.catalog.path}: unsupported catalog field {key!r}.")
    spaces = {key: space for space in layout.workspaces for key in space["layout"]}
    imported = {"settings": layout.raw.get("settings", {}), "activeWorkspace": layout.settings["activeWorkspaceId"],
                "workspaces": [], "shells": [], "panes": {}}
    for space in layout.workspaces:
        options = {k: v for k, v in space.items() if k not in ("name", "layout")}
        imported["workspaces"].append(dict(options, workspace=space["name"]))
    team = {"members": {}, "paneIds": {}, "positions": {}, "imported": imported}
    agents = {}
    for pane in layout.panes:
        key, name, template = pane["id"], pane["title"], pane["template"]
        position = dict(spaces[key]["layout"][key], workspace=spaces[key]["name"])
        if pane["kind"] == "shell":
            imported["shells"].append(dict(id=key, name=name, template=template, position=position))
            continue
        recipe = catalog.get("pane_templates", {}).get(template, {})
        for field in recipe.keys() - {"template_type", "readyAfter", "argsAppend", "pathPrepend"}:
            raise ValueError(f"{template}: unsupported field {field!r}.")
        if any("${" in arg for arg in recipe.get("argsAppend", [])):
            raise ValueError(f"{template}: use literal model and effort values in argsAppend before importing.")
        kind = recipe.get("template_type")
        agents[name] = agent_settings(pane, kind)
        slot = f"member-{len(agents)}"
        team["members"][name] = {"jobTitle": pane["job_title"], "reportsTo": None}
        team["paneIds"][name] = slot
        team["positions"][name] = position
        imported["panes"][slot] = dict(id=key, type=kind, readyAfter=pane.get("readyAfter", []))
    directory = {"version": 1, "agents": agents, "teams": {"Import": team}}
    directory_document(store.path, directory)
    files = profile_files(directory, "Import")
    check_conversion(layout, offline_layout(store, store.path.parent / "teams/Import", files))
    inputs = (layout.source, layout.catalog.source, layout._defaults_document.source)
    revision = sha256("\0".join(inputs).encode()).hexdigest()
    return {"source": source, "revision": revision, "name": layout.path.parent.name, "agents": agents,
            "team": team, "startup": bool(layout.startup_cmd)}


def verify_import(store, directory, name, receipt):
    team = directory["teams"][name]
    if "imported" not in team:
        return
    if not isinstance(receipt, dict):
        raise ValueError("Preview the source before importing.")
    snapshot = inspect_source(store, receipt.get("source"))
    if snapshot["revision"] != receipt.get("revision") or team["imported"] != snapshot["team"]["imported"]:
        raise TeamConflict("Source layout or catalog changed. Preview the import again.")
    by_slot = {slot: member for member, slot in team["paneIds"].items()}
    if set(by_slot) != set(snapshot["team"]["paneIds"].values()):
        raise ValueError("Keep the original roster until the team is saved.")
    for original, slot in snapshot["team"]["paneIds"].items():
        member = by_slot[slot]
        if (directory["agents"][member] != snapshot["agents"][original]
                or team["members"][member]["jobTitle"] != snapshot["team"]["members"][original]["jobTitle"]):
            raise ValueError("Keep the imported AI settings and titles until the team is saved.")
