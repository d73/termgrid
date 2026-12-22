"""Offline, source-located validation for the organization's team authoring document."""

import json
import re
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from unicodedata import normalize

from backend.config_fields import Field, check_keys, require, validate_id
from backend.jsonc import Document
from backend.pane_workspace import pane_job_title, pane_workspace_paths, reserved_windows_name
from backend.team_providers import PROVIDERS, TEMPLATES

EMPTY_DIRECTORY = '{"version": 1, "agents": {}, "teams": {}}\n'


def profile_name(name):
    return "team-" + sha256(name.encode()).hexdigest()[:20]


def name_key(name):
    return normalize("NFKC", name).casefold()


def generation_for(agents, name):
    """An immutable archive set determines a fresh workspace for each subsequent use of a name."""
    history = sorted(key for key, agent in agents.items()
                     if agent.get("originalName") and name_key(agent["originalName"]) == name_key(name))
    return sha256("\0".join(history).encode()).hexdigest()[:24] if history else None


def named_entries(field, *, agents=False, archives=False):
    seen = {}
    for name, entry in field.members().items():
        key = name_key(name)
        base = name
        if archives and isinstance(entry.value, dict) and "originalName" in entry.value:
            base = entry.at("originalName").text()
            stamp = require(entry.members(), "retiredAt", entry).text()
            try:
                date = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")
            except ValueError as exc:
                raise entry.error("invalid retirement timestamp") from exc
            prefix = base + ".deleted." + date.strftime("%Y%m%dT%H%M%SZ")
            if entry.value.get("status") != "retired" or not re.fullmatch(re.escape(prefix) + r"(?:-\d+)?", name):
                raise entry.error("invalid retirement archive name")
        if (not base or base != base.strip() or len(base) > 80 or base.endswith(".")
                or not base.isprintable() or any(c in '<>:"/\\|?*' for c in base)
                or reserved_windows_name(base) or re.search(r"\.deleted(?:\.|$)", name_key(base))
                or agents and ".generation-" in name_key(base)):
            raise entry.error(f"invalid or reserved name {name!r}")
        if agents:
            if any(c.isspace() for c in name):
                raise entry.error("Pane names cannot contain spaces.")
            root = field.document.path.parent.parent
            pane_workspace_paths(root, base, root.parent / "Temp" / base, entry)
        if key in seen:
            raise entry.error(f"duplicate names {seen[key]!r} and {name!r}")
        seen[key] = name
        yield name, entry


def validate_agent(entry):
    fields = entry.members()
    allowed = {"ai", "model", "effort", "status"}
    if "originalName" in fields:
        allowed.update({"originalName", "retiredAt", "lastTeam", "lastTitle", "approvedText", "archivedTeam"})
        if "archivedTeam" in fields:
            require(fields, "lastTeam", entry).text()
            original = fields["originalName"].text()
            archived = fields["archivedTeam"]
            if set(require(archived.members(), "members", archived).members()) != {original}:
                raise archived.error("expected the final member of the archived team")
            validate_team(archived, {name_key(original): (original, {})})
            allowed.add("archivedProjects")
            if "archivedProjects" in fields:
                for project in fields["archivedProjects"].elements():
                    props = project.members()
                    check_keys(props, {"name", "path"})
                    require(props, "name", project).text()
                    project_path(require(props, "path", project).text())
        for key in ("lastTeam", "lastTitle", "approvedText"):
            if key in fields:
                fields[key].text(multiline=key == "approvedText")
    check_keys(fields, allowed)
    ai = require(fields, "ai", entry)
    if ai.text() not in PROVIDERS:
        raise ai.error("expected claude, codex or agy")
    if "status" in fields and fields["status"].text() not in {"active", "on_leave", "retired"}:
        raise fields["status"].error("expected active, on_leave or retired")
    for key in ("model", "effort"):
        if key in fields:
            value = fields[key].text()
            if value != value.strip() or value.startswith("-") or "${" in value:
                raise fields[key].error("expected a provider setting without flags or padding")
    if "effort" in fields and fields["effort"].value not in PROVIDERS[ai.value].efforts:
        raise fields["effort"].error(f"Unsupported effort for {ai.value}. Choose provider default.")


def validate_positions(field, members, shells=()):
    entries = field.members()
    if set(entries) != set(members):
        raise field.error("positions must include every team member exactly once")
    for shell in shells:
        entries["shell " + shell.at("id").text()] = shell.at("position")
    occupied = {}
    for name, position in entries.items():
        values = position.members()
        check_keys(values, {"workspace", "x", "y", "w", "h"})
        space = require(values, "workspace", position).text()
        if space != space.strip() or len(space) > 80 or "${" in space:
            raise position.error("invalid workspace name")
        coords = [require(values, k, position).value for k in ("x", "y", "w", "h")]
        if any(type(v) is not int for v in coords):
            raise position.error("pane positions must be integers")
        x, y, w, h = coords
        if min(x, y) < 0 or min(w, h) < 3 or x + w > 12 or y + h > 96:
            raise position.error("outside the 12-column grid or smaller than 3 by 3")
        for col in range(x, x + w):
            for row in range(y, y + h):
                key = (name_key(space), col, row)
                if key in occupied:
                    raise position.error(f"{name!r} overlaps {occupied[key]!r}")
                occupied[key] = name


def validate_import(field, ids):
    fields = field.members()
    check_keys(fields, {"panes", "shells", "settings", "workspaces", "activeWorkspace"})
    require(fields, "settings", field).members()
    require(fields, "activeWorkspace", field).text()
    for space in require(fields, "workspaces", field).elements():
        props = space.members()
        check_keys(props, {"workspace", "id", "type", "url", "maximized", "layoutStyle",
                           "minColumnWidthPx", "minRowHeightPx"})
        if "type" in props:
            kind = props["type"].text()
            if kind not in ("web", "chrome", "webview2"):
                raise props["type"].error("unsupported imported workspace type")
            if kind == "web" or "url" in props:
                require(props, "url", space).text()
        elif "url" in props:
            raise props["url"].error("only web workspaces accept a URL")
        validate_id(require(props, "id", space))
        require(props, "workspace", space).text()
    for key, pane in require(fields, "panes", field).members().items():
        props = pane.members()
        check_keys(props, {"id", "type", "readyAfter"})
        validate_id(require(props, "id", pane))
        if key not in ids or require(props, "type", pane).text() not in TEMPLATES:
            raise pane.error("unsupported imported member or template type")
        for target in require(props, "readyAfter", pane).elements():
            validate_id(target)
    shells = require(fields, "shells", field).elements()
    for shell in shells:
        props = shell.members()
        check_keys(props, {"id", "name", "template", "position"})
        validate_id(require(props, "id", shell))
        require(props, "name", shell).text()
        require(props, "position", shell).members()
        if require(props, "template", shell).text() not in ("powershell", "cmd"):
            raise shell.error("unsupported shell template")
    return shells


def validate_team(entry, agents):
    fields = entry.members()
    check_keys(fields, {"members", "groups", "agreement", "order", "positions", "paneIds", "imported", "profileId", "meetingSpace"})
    if "meetingSpace" in fields:
        space = fields["meetingSpace"].text()
        if "${" in space:
            raise fields["meetingSpace"].error("Collaboration space names cannot contain ${.")
        if space != space.strip() or len(space) > 40 or not space.isprintable():
            raise fields["meetingSpace"].error("Enter a collaboration space name of up to 40 printable characters.")
    if "profileId" in fields and not re.fullmatch(r"team-[0-9a-f]{20}", fields["profileId"].text()):
        raise entry.error("Invalid managed profile ID.")
    if "agreement" in fields:
        fields["agreement"].text(allow_empty=True, multiline=True)
    roster = require(fields, "members", entry)
    members = dict(named_entries(roster, agents=True))
    if not 1 <= len(members) <= 32:
        raise roster.error("a team needs 1 to 32 members")
    if "paneIds" in fields:
        ids = fields["paneIds"].members()
        values = [v.text() for v in ids.values()]
        if (set(ids) != set(members) or len(set(values)) != len(ids)
                or any(not re.fullmatch(r"member-[1-9][0-9]?", v) for v in values)):
            raise fields["paneIds"].error("expected a unique managed pane ID for each member")
    shells = ()
    if "imported" in fields:
        slots = require(fields, "paneIds", entry).value.values()
        shells = validate_import(fields["imported"], slots)
        require(fields, "positions", entry)
    if "positions" in fields:
        validate_positions(fields["positions"], members, shells)
    if "order" in fields:
        order = [item.text() for item in fields["order"].elements()]
        if len(order) != len(members) or set(order) != members.keys():
            raise fields["order"].error("order must list every member exactly once")
    groups = dict(named_entries(fields["groups"])) if "groups" in fields else {}
    if len(groups) > 32:
        raise fields["groups"].error("a team can have at most 32 groups")
    reserved = {name_key(n) for n in members} | {"you"}
    for name, group in groups.items():
        if name_key(name) in reserved:
            raise group.error("choose a group name distinct from members and You")
        check_keys(group.members(), {"reportsTo"})
    for name, member in members.items():
        canonical = agents.get(name_key(name))
        if canonical is None:
            raise member.error(f"unknown agent {name!r}")
        agent_name, agent = canonical
        if name != agent_name:
            raise member.error(f"use the directory spelling {agent_name!r} for {name!r}")
        if agent.get("status") == "retired":
            raise member.error("a retired agent cannot belong to a team")
        values = member.members()
        check_keys(values, {"jobTitle", "reportsTo", "instructions", "instructionSource"})
        if "instructionSource" in values:
            source = values["instructionSource"].text()
            if source not in ("generated", "custom") or (source == "custom") != ("instructions" in values):
                raise values["instructionSource"].error("Only custom responsibilities include instructions")
        pane_job_title(require(values, "jobTitle", member))
        if "instructions" in values:
            values["instructions"].text(allow_empty=True, multiline=True)
    validate_reporting(members | groups)


def validate_reporting(nodes):
    managers = {}
    for name, node in nodes.items():
        manager = node.members().get("reportsTo")
        parent = None if manager is None or manager.value is None else manager.text()
        if manager is not None and parent is not None:
            if parent == name:
                raise manager.error("a member cannot report to themselves")
            if parent not in nodes:
                raise manager.error(f"manager {parent!r} must be in this team")
        managers[name] = parent
    for name in nodes:
        chain = []
        while name is not None:
            if name in chain:
                raise nodes[name].error("reporting cycle: " + " → ".join([*chain, name]))
            chain.append(name)
            name = managers[name]


def project_path(value):
    if not isinstance(value, str) or not value.isprintable():
        raise ValueError("Enter an absolute local project folder.")
    path = Path(value)
    if (not path.is_absolute() or path.drive.startswith("\\") or path == path.parent
            or any(part.endswith((" ", ".")) or reserved_windows_name(part)
                   or any(c in '<>:"|?*' for c in part) for part in path.parts[1:])):
        raise ValueError("Choose a local folder below a drive root, without parent traversal.")
    return path


def validate_projects(field, teams):
    paths = set()
    for item in field.elements():
        fields = item.members()
        check_keys(fields, {"name", "path", "teams"})
        if len(require(fields, "name", item).text()) > 100:
            raise item.error("use a project name of at most 100 characters")
        try:
            path = project_path(require(fields, "path", item).text())
        except ValueError as exc:
            raise item.error(str(exc)) from exc
        if path in paths:
            raise item.error("duplicate project folder")
        paths.add(path)
        links = [entry.text() for entry in require(fields, "teams", item).elements()]
        if not links or len(set(links)) != len(links) or not set(links) <= teams.keys():
            raise item.error("link each project to distinct saved teams")


def validate_directory(document):
    root = Field(document, document.root)
    fields = root.members()
    check_keys(fields, {"version", "agents", "teams", "projects"})
    version = require(fields, "version", root)
    if type(version.value) is not int or version.value != 1:
        raise version.error("expected team configuration version 1")
    agents = {}
    for name, entry in named_entries(require(fields, "agents", root), agents=True, archives=True):
        validate_agent(entry)
        agents[name_key(name)] = (name, entry.value)
    owners = {}
    profiles = set()
    if "projects" in fields:
        validate_projects(fields["projects"], require(fields, "teams", root).members())
    for team_name, team in named_entries(require(fields, "teams", root)):
        validate_team(team, agents)
        identity = team.value.get("profileId", profile_name(team_name))
        if identity in profiles:
            raise team.error("That profile already belongs to a saved team. Choose another name.")
        profiles.add(identity)
        for name, member in team.members()["members"].members().items():
            if name in owners:
                raise member.error(f"{name!r} already belongs to {owners[name]!r}. "
                                   f"Use a new name for {team_name!r}.")
            owners[name] = team_name
    return document


def directory_document(path, value):
    source = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    return validate_directory(Document(path, source))


def affected_teams(before, after):
    def snapshot(directory, name):
        team = directory["teams"].get(name)
        if team is not None:
            return team, {agent: directory["agents"][agent] for agent in team["members"]}
        return None

    names = before["teams"].keys() | after["teams"].keys()
    return sorted((n for n in names if snapshot(before, n) != snapshot(after, n)), key=name_key)
