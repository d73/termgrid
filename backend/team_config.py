"""Offline, source-located validation for the organization's team authoring document."""

import json
import re
from unicodedata import normalize

from backend.config_fields import Field, check_keys, require
from backend.jsonc import Document
from backend.pane_catalog import pane_workspace_paths, reserved_windows_name

PROVIDERS = {"claude": "claude", "codex": "codex", "agy": "antigravity"}
EMPTY_DIRECTORY = '{"version": 1, "agents": {}, "teams": {}}\n'


def name_key(name):
    return normalize("NFKC", name).casefold()


def named_entries(field, *, agents=False):
    seen = {}
    for name, entry in field.members().items():
        key = name_key(name)
        if (not name or name != name.strip() or len(name) > 80 or name.endswith(".")
                or not name.isprintable() or any(c in '<>:"/\\|?*' for c in name)
                or reserved_windows_name(name) or re.search(r"\.deleted(?:\.|$)", key)):
            raise entry.error(f"invalid or reserved name {name!r}")
        if agents:
            if any(c.isspace() for c in name):
                raise entry.error("Pane names cannot contain spaces.")
            root = field.document.path.parent.parent
            pane_workspace_paths(root, name, root.parent / "Temp" / name, entry)
        if key in seen:
            raise entry.error(f"duplicate names {seen[key]!r} and {name!r}")
        seen[key] = name
        yield name, entry


def validate_agent(entry):
    fields = entry.members()
    check_keys(fields, {"ai", "model", "effort", "status"})
    ai = require(fields, "ai", entry)
    if ai.text() not in PROVIDERS:
        raise ai.error("expected claude, codex or agy")
    if "status" in fields and fields["status"].text() not in {"active", "on_leave", "retired"}:
        raise fields["status"].error("expected active, on_leave or retired")
    for key in ("model", "effort"):
        if key in fields:
            value = fields[key].text()
            if value != value.strip() or value.startswith("-"):
                raise fields[key].error("expected a provider setting without flags or padding")


def validate_team(entry, agents):
    fields = entry.members()
    check_keys(fields, {"members", "agreement", "order"})
    if "agreement" in fields:
        fields["agreement"].text(allow_empty=True, multiline=True)
    roster = require(fields, "members", entry)
    members = dict(named_entries(roster, agents=True))
    if not 1 <= len(members) <= 32:
        raise roster.error("a team needs 1 to 32 members")
    if "order" in fields:
        order = [item.text() for item in fields["order"].elements()]
        if len(order) != len(members) or set(order) != members.keys():
            raise fields["order"].error("order must list every member exactly once")
    managers = {}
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
        check_keys(values, {"jobTitle", "reportsTo", "instructions"})
        require(values, "jobTitle", member).text()
        if "instructions" in values:
            values["instructions"].text(allow_empty=True, multiline=True)
        manager = values.get("reportsTo")
        parent = None if manager is None or manager.value is None else manager.text()
        if parent == name:
            raise manager.error("a member cannot report to themselves")
        if parent is not None and parent not in members:
            raise manager.error(f"manager {parent!r} must be in this team")
        managers[name] = parent
    for name in members:
        chain = []
        while name is not None:
            if name in chain:
                raise members[name].error("reporting cycle: " + " → ".join([*chain, name]))
            chain.append(name)
            name = managers[name]


def validate_directory(document):
    root = Field(document, document.root)
    fields = root.members()
    check_keys(fields, {"version", "agents", "teams"})
    version = require(fields, "version", root)
    if type(version.value) is not int or version.value != 1:
        raise version.error("expected team configuration version 1")
    agents = {}
    for name, entry in named_entries(require(fields, "agents", root), agents=True):
        validate_agent(entry)
        agents[name_key(name)] = (name, entry.value)
    for _, team in named_entries(require(fields, "teams", root)):
        validate_team(team, agents)
    return document


def directory_document(path, value):
    source = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    return validate_directory(Document(path, source))


def affected_teams(before, after):
    def snapshot(directory, name):
        team = directory["teams"].get(name)
        if team is not None:
            return team, {agent: directory["agents"][agent] for agent in team["members"]}

    names = before["teams"].keys() | after["teams"].keys()
    return sorted((n for n in names if snapshot(before, n) != snapshot(after, n)), key=name_key)
