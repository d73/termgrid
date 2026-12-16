"""Compile approved local teams into ordinary TermGrid layouts without launching them."""

import json
import os
import shutil
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.config_expansion import environment
from backend.layout_config import auto_tile, load_layout
from backend.pane_catalog import Catalog, check_workspace_directory, pane_workspace_paths
from backend.pane_instructions import Instruction, digest, regular_file_bytes, update
from backend.paths import _checked_layout_exists
from backend.team_config import PROVIDERS, directory_document, generation_for
from backend.team_folders import prepare_folders
from backend.team_store import TeamConflict, refresh_rosters

DESTINATIONS = {"claude": "CLAUDE.md", "agy": "GEMINI.md", "codex": "AGENTS.md"}
BIN_DIRS = {"claude": "${USERPROFILE}/.local/bin", "agy": "${LOCALAPPDATA}/agy/bin"}


def providers():
    result = {}
    for ai in PROVIDERS:
        extra = os.path.expandvars(BIN_DIRS.get(ai, ""))
        search = os.pathsep.join(filter(None, (extra, os.environ.get("PATH"))))
        result[ai] = bool(shutil.which(ai, path=search))
    return result


def recipe(agent):
    ai = agent["ai"]
    result = {"template_type": PROVIDERS[ai] + "_wrapper"}
    if ai in BIN_DIRS:
        result["pathPrepend"] = [BIN_DIRS[ai]]
    args = []
    if "model" in agent:
        args.extend(["--model", agent["model"]])
    effort = agent.get("effort")
    if effort:
        if ai == "codex":
            args.extend(["--config", f'model_reasoning_effort="{effort}"'])
        else:
            args.extend(["--effort", effort])
    if args:
        result["argsAppend"] = ["--", *args]
    return result


LEAD_TEXT = "Coordinate requests, assign work, review results and report completion to the human manager."


def worker_text(role, team, manager):
    return (f"Carry out the work of the {role} on {team}. Confirm scope, report blockers and hand off results "
            f"to {manager or 'the human manager'}.")


def launch_text(directory, team_name, member):
    """Leave is temporary. Resolve reporting for launch without rewriting approved documents."""
    team = directory["teams"][team_name]
    members = team["members"]
    available = {n for n in members if directory["agents"][n].get("status") != "on_leave"}
    if len(available) == len(members):
        return render_member(team, member)
    active = {}
    for name, role in members.items():
        if name not in available:
            continue
        parent = role.get("reportsTo")
        while parent and parent not in available:
            parent = members[parent].get("reportsTo")
        active[name] = role | {"reportsTo": parent}
        if role.get("instructions") == worker_text(role["jobTitle"], team_name, role.get("reportsTo")):
            active[name]["instructions"] = worker_text(role["jobTitle"], team_name, parent)
    for name, role in active.items():
        if role.get("instructions") == LEAD_TEXT and not any(r["reportsTo"] == name for r in active.values()):
            role["instructions"] = worker_text(role["jobTitle"], team_name, role["reportsTo"])
    return render_member(team | {"members": active}, member)


def render_member(team, name):
    member = team["members"][name]
    reports = [n for n, m in team["members"].items() if m.get("reportsTo") == name]
    lines = [f"# {name} · {member['jobTitle']}", f"Reports to {member.get('reportsTo') or 'the human manager'}.",
             "Direct reports: " + (", ".join(reports) or "none") + "."]
    if team.get("includeRoster"):
        lines.extend(["", "## Current team", ""])
        for colleague, role in team["members"].items():
            manager = role.get("reportsTo") or "the human manager"
            lines.append(f"- {colleague} · {role['jobTitle']} · reports to {manager}")
    for title, content in (("Responsibilities", member.get("instructions")), ("Team agreement", team.get("agreement"))):
        if content:
            lines.extend(["", "## " + title, "", content])
    return "\n".join(lines) + "\n"


def seating(team, panes):
    ids = [p["id"] for p in panes]
    managers = {m.get("reportsTo") for m in team["members"].values()} - {None}
    if len(managers) == 1 and 2 <= len(ids) <= 5:
        # Seat the lead first by default. A manual swap moves the occupant, not the slot.
        layout = {ids[0]: {"x": 0, "y": 0, "w": 12, "h": 6}}
        for key, rect in auto_tile(ids[1:]).items():
            layout[key] = rect | {"y": 6 + rect["y"] // 2, "h": rect["h"] // 2}
        return layout
    return auto_tile(ids)


def profile_name(name):
    return "team-" + sha256(name.encode()).hexdigest()[:20]


def profile_files(directory, name):
    team = directory["teams"][name]
    imported = team.get("imported", {})
    agents = directory["agents"]
    recipes, panes, outputs = {}, [], {}
    slots = []
    for index, member in enumerate(team.get("order", team["members"]), 1):
        if "${" in member:
            raise ValueError("Agent names cannot contain configuration variables.")
        agent = agents[member]
        key = team.get("paneIds", {}).get(member, f"member-{index}")
        binding = imported.get("panes", {}).get(key, {})
        slots.append({"id": binding.get("id", key)})
        if agent.get("status") == "on_leave":
            continue
        item = recipes[key] = recipe(agent)
        if generation := generation_for(agents, member):
            item["workspaceGeneration"] = generation
        if agent["ai"] == "codex" and binding.get("type") in ("codex_leader", "codex_worker"):
            item["template_type"] = binding["type"]
            if "argsAppend" in item:
                item["argsAppend"] = item["argsAppend"][1:]
        if binding.get("readyAfter"):
            item["readyAfter"] = binding["readyAfter"]
        panes.append({"id": binding.get("id", key), "template": key, "name": member,
                      "job_title": team["members"][member]["jobTitle"]})
        outputs[key + ".md"] = render_member(team, member)
    available = {p["id"] for p in [*panes, *imported.get("shells", [])]}
    for item in recipes.values():
        if "readyAfter" in item:
            dependencies = [key for key in item.pop("readyAfter") if key in available]
            if dependencies:
                item["readyAfter"] = dependencies
    catalog = {"extends": {"pane_templates": ["powershell", "cmd", "other"],
                           "template_types": sorted({r["template_type"] for r in recipes.values()})},
               "pane_templates": recipes}
    spaces = {s["workspace"]: dict(s, panes=[], layout={}) for s in imported.get("workspaces", [])}

    def place(pane, position):
        rect = position.copy()
        space = rect.pop("workspace")
        group = spaces.setdefault(space, {"workspace": space, "panes": [], "layout": {}})
        group["panes"].append(pane)
        group["layout"][pane["id"]] = rect

    for shell in imported.get("shells", []):
        place({k: shell[k] for k in ("name", "id", "template")}, shell["position"])
    if imported or (team.get("positions") and panes):
        for pane in panes:
            place(pane, team["positions"][pane["name"]])
    else:
        rects = {key: rect for key, rect in seating(team, slots).items() if key in available}
        spaces["AI"] = {"workspace": "AI", "panes": panes, "layout": rects}
    for group in spaces.values():
        if group.get("maximized") and group["maximized"] not in group["layout"]:
            group["maximized"] = None
    layout = {"profile": profile_name(name), "config_file": "config.jsonc",
              "workspaces": list(spaces.values())}
    if imported:
        layout.update(settings=imported["settings"], activeWorkspace=imported["activeWorkspace"])
    for filename, value in (("start.jsonc", layout), ("config.jsonc", catalog)):
        outputs[filename] = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    return {key: text.encode() for key, text in outputs.items()}


def offline_layout(store, folder, files):
    catalog = Catalog.load(folder / "config.jsonc", store.root, environment(), source=files["config.jsonc"].decode())
    return load_layout(folder / "start.jsonc", root=store.root, source=files["start.jsonc"].decode(),
                       catalog_snapshot=catalog, allow_missing_workspaces=True, offline=True)


def preview(store, directory, name):
    directory_document(store.path, directory)
    if not isinstance(name, str) or name not in directory["teams"]:
        raise ValueError("Choose a team from the directory.")
    folder = store.profile_folder(name)
    files = profile_files(directory, name)
    layout = offline_layout(store, folder, files)
    spaces = {key: space for space in layout.workspaces for key in space["layout"]}
    members = [{"name": p["title"], "destination": DESTINATIONS[directory["agents"][p["title"]]["ai"]],
                "workspace": spaces[p["id"]]["name"], "rect": spaces[p["id"]]["layout"][p["id"]],
                "text": launch_text(directory, name, p["title"])}
               for p in layout.panes if p["kind"] != "shell"]
    team = directory["teams"][name]
    order = list(team.get("order", team["members"]))
    if len(members) < len(order):
        suggested = seating(team, [{"id": n} for n in order])
        for member in order:
            agent = directory["agents"][member]
            if agent.get("status") != "on_leave":
                continue
            rect = team.get("positions", {}).get(member, suggested[member]).copy()
            members.append({"name": member, "workspace": rect.pop("workspace", "AI"), "rect": rect,
                            "onLeave": True, "destination": DESTINATIONS[agent["ai"]],
                            "text": render_member(team, member)})
        members.sort(key=lambda entry: order.index(entry["name"]))
    return folder, files, members


def verify_files(root, folder, files):
    for filename, content in files.items():
        path = folder / filename
        if not _checked_layout_exists(root, path) or regular_file_bytes(path) != content:
            raise TeamConflict(f"Missing or externally changed team file: {path}. Restore it before launch.")


@contextmanager
def stage_profile(store, folder, files):
    # Publish a complete folder before the directory commit. Identical orphaned
    # output from an interrupted save is safe to reuse on retry.
    _checked_layout_exists(store.root, folder / "start.jsonc")
    folder.parent.mkdir(exist_ok=True)
    if folder.exists():
        verify_files(store.root, folder, files)
        yield
        return
    with TemporaryDirectory(dir=folder.parent) as temp:
        staged = Path(temp) / "profile"
        staged.mkdir()
        for filename, content in files.items():
            (staged / filename).write_bytes(content)
        staged.rename(folder)
        try:
            yield
        except Exception:
            verify_files(store.root, folder, files)
            if set(p.name for p in folder.iterdir()) == set(files):
                folder.rename(staged)
            raise


def create_team(store, directory, name, revision, *, receipt=None):
    from backend.team_import import verify_import

    folder, files, members = preview(store, directory, name)
    before, current = store.read()
    if current != revision:
        raise TeamConflict("Directory changed. Reload before creating this team.")
    old = before.root.value
    directory = refresh_rosters(old, directory)
    if name in old["teams"] or directory["teams"] != (old["teams"] | {name: directory["teams"][name]}):
        raise TeamConflict("Create one new team without changing other teams.")
    if any(directory["agents"].get(n) != a for n, a in old["agents"].items()):
        raise TeamConflict("Creating a team cannot change existing agents.")

    def publish(candidate):
        verify_import(store, candidate.root.value, name, receipt)
        return stage_profile(store, folder, files)

    result = store.save(directory, revision, stage=publish)
    return result | {"path": str(folder / "start.jsonc"), "members": members}


def preflight_team(store, name, *, switching=False):
    from backend.team_activation import check_sessions, launch_roster, validate_profile

    directory = store.read()[0].root.value
    folder, files, _ = preview(store, directory, name)
    active = launch_roster(directory, name)
    # A switch disconnects the local sessions before TeamLease checks again.
    if not switching:
        check_sessions(store, active)
    verify_files(store.root, folder, files)
    available = providers()
    required = {directory["agents"][member]["ai"] for member in active}
    missing = sorted(required - {k for k, v in available.items() if v})
    if missing:
        raise ValueError("Install or add these CLIs to PATH before launching: " + ", ".join(missing))
    layout = load_layout(folder / "start.jsonc", root=store.root)
    validate_profile(store.root, layout)
    instruction_plan(store, layout, name)
    return layout


def instruction_plan(store, layout, name):
    directory = store.read()[0].root.value
    files = profile_files(directory, name)
    verify_files(store.root, layout.path.parent, files)
    location = layout.catalog.location
    items = []
    for pane in layout.panes:
        if pane["kind"] == "shell":
            continue
        member = pane["title"]
        paths = pane_workspace_paths(store.root, member, Path(pane["cwd"]), location,
                                     pane.get("workspaceGeneration"))
        for path in paths:
            check_workspace_directory(path, location)
        destination = paths[1] / DESTINATIONS[directory["agents"][member]["ai"]]
        body = launch_text(directory, name, member).encode()
        previous = regular_file_bytes(destination)
        if previous is not None:
            header, _, original = previous.partition(b"\n")
            if header != f"<!-- TermGrid team sha256={digest(original)} -->".encode():
                raise TeamConflict(f"Existing instructions have local changes. Review {destination} before launch.")
        desired = f"<!-- TermGrid team sha256={digest(body)} -->\n".encode() + body
        items.append(Instruction(paths, destination, desired, previous))
    return items


def publish_instructions(store, layout, name):
    for item in instruction_plan(store, layout, name):
        prepare_folders(store.root, item.paths, layout.catalog.location)
        update(item, layout.catalog.location)
