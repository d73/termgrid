"""Validate pane launch fields independently of template inheritance."""

import ntpath
import re

from backend.config_fields import check_keys, require
from backend.pane_workspace import valid_role_stem
from backend.paths import static_root

BADGE_ICON_FILE = re.compile(r"assets/badges/[A-Za-z0-9_-]+\.svg")
BOOLEANS = {"autoStart", "ptyBridge", "elevated", "other", "configuredShell", "configurable", "paneWorkspace"}
TEXT = {"cwd", "role", "kind", "label", "icon", "shellType", "startupCommand", "managedAgent", "mode"}
RECIPE_FIELDS = BOOLEANS | TEXT | {
    "executable", "args", "pathPrepend", "env", "readyAfter", "readyTimeout", "requires", "requiresServices", "badge",
    "instructions", "workspaceGeneration",
}


def check_recipe(fields, services, root, environ):
    check_keys(fields, RECIPE_FIELDS)
    for key, location in fields.items():
        if key == "mode" and not location.deferred and location.value != "stream":
            raise location.error("managed agent mode must be stream")
        if key == "managedAgent" and not location.deferred and location.value not in ("codex", "claude", "agy"):
            raise location.error("managedAgent must be codex, claude or agy")
        if key in BOOLEANS and type(location.value) is not bool:
            raise location.error(f"{key} must be a boolean")
        if key == "kind" and not location.deferred and location.value not in ("shell", "pane"):
            raise location.error("kind must be 'shell' or 'pane'")
        if key == "readyTimeout" and (type(location.value) is not int or location.value < 1):
            raise location.error("readyTimeout must be a positive number of seconds")
        if key in TEXT:
            command = key == "startupCommand"
            location.text(allow_empty=command, multiline=command)
        elif key in {"args", "pathPrepend", "readyAfter", "requires"}:
            entries = [location] if key == "readyAfter" and isinstance(location.value, str) else location.elements()
            for entry in entries:
                entry.text(allow_empty=key == "args", multiline=key == "args")
        elif key == "requiresServices":
            for entry in location.elements():
                name = entry.text()
                if not entry.deferred and name not in services:
                    raise entry.error(f"unknown service {entry.describe(repr(name))}")
        elif key == "env":
            for name, entry in location.members().items():
                if not name or "=" in name or "\0" in name:
                    raise entry.error("invalid environment variable name")
                entry.text(allow_empty=True, multiline=True)
        elif key == "executable":
            executable_candidates(location)
        elif key == "instructions":
            instruction = location.members()
            check_keys(instruction, {"master", "destination"})
            master = require(instruction, "master", location)
            stem, suffix = ntpath.splitext(master.text())
            if not master.deferred and (suffix != ".md" or not valid_role_stem(stem)):
                raise master.error("instruction master must be a role Markdown basename beside the catalog")
            destination = require(instruction, "destination", location)
            if destination.text() not in {"AGENTS.md", "CLAUDE.md", "GEMINI.md"} and not destination.deferred:
                raise destination.error("instruction destination must be AGENTS.md, CLAUDE.md or GEMINI.md")
        elif key == "badge":
            badge = location.members()
            check_keys(badge, {"colors", "fillPath", "strokePath", "iconFile"})
            colors = require(badge, "colors", location).elements()
            if not 1 <= len(colors) <= 2:
                raise location.error("badge colors must contain one or two six-digit hex colors")
            for color in colors:
                if not re.fullmatch(r"#[0-9a-fA-F]{6}", color.text()) and not color.deferred:
                    raise color.error("badge colors must contain one or two six-digit hex colors")
            inline_paths = badge.keys() & {"fillPath", "strokePath"}
            if "iconFile" in badge:
                icon = badge["iconFile"]
                if inline_paths:
                    raise icon.error("badge iconFile cannot be combined with fillPath or strokePath")
                check_badge_icon_file(icon, root, environ)
            elif not inline_paths:
                raise location.error("badge requires an iconFile, fillPath, or strokePath")
            for path in inline_paths:
                badge[path].text()


def check_badge_icon_file(location, root, environ):
    value = location.text()
    if location.deferred:
        return
    if not BADGE_ICON_FILE.fullmatch(value):
        raise location.error("badge iconFile must use assets/badges/<name>.svg")
    try:
        static = static_root(root, environ).resolve()
        resolved = (static / value).resolve()
    except (OSError, RuntimeError) as error:
        raise location.error("could not resolve badge iconFile") from error
    if not resolved.is_relative_to(static / "assets" / "badges"):
        raise location.error("badge iconFile resolves outside static/assets/badges")


def executable_candidates(location):
    value = location.value
    if isinstance(value, str):
        return [location.text()]
    fields = location.members()
    check_keys(fields, {"findOnPath"})
    candidates = require(fields, "findOnPath", location).elements()
    if not candidates:
        raise location.error("findOnPath needs at least one executable")
    return [item.text() for item in candidates]
