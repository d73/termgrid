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
from backend.team_config import PROVIDERS, directory_document
from backend.team_store import TeamConflict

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
        if "${" in agent["model"]:
            raise ValueError("Model names cannot contain configuration variables.")
        args.extend(["--model", agent["model"]])
    effort = agent.get("effort")
    if effort:
        supported = {"low", "medium", "high", "xhigh" if ai == "codex" else "max"}
        if ai == "agy" or effort not in supported:
            raise ValueError(f"Unsupported effort for {ai}. Choose provider default.")
        if ai == "codex":
            args.extend(["--config", f'model_reasoning_effort="{effort}"'])
        else:
            args.extend(["--effort", effort])
    if args:
        result["argsAppend"] = ["--", *args]
    return result


def render_member(team, name):
    member = team["members"][name]
    reports = [n for n, m in team["members"].items() if m.get("reportsTo") == name]
    lines = [f"# {name} · {member['jobTitle']}", f"Reports to {member.get('reportsTo') or 'the human manager'}.",
             "Direct reports: " + (", ".join(reports) or "none") + "."]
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


def profile_files(directory, name):
    team = directory["teams"][name]
    agents = directory["agents"]
    recipes, panes, outputs = {}, [], {}
    for index, member in enumerate(team.get("order", team["members"]), 1):
        if "${" in member:
            raise ValueError("Agent names cannot contain configuration variables.")
        agent = agents[member]
        if agent.get("status") == "on_leave":
            continue
        key = team.get("paneIds", {}).get(member, f"member-{index}")
        recipes[key] = recipe(agent)
        panes.append({"id": key, "template": key, "name": member, "job_title": team["members"][member]["jobTitle"]})
        outputs[key + ".md"] = render_member(team, member)
    catalog = {"extends": {"pane_templates": ["powershell", "cmd", "other"],
                           "template_types": sorted({r["template_type"] for r in recipes.values()})},
               "pane_templates": recipes}
    spaces = {}
    if team.get("positions") and panes:
        for pane in panes:
            rect = team["positions"][pane["name"]].copy()
            space = rect.pop("workspace")
            group = spaces.setdefault(space, {"workspace": space, "panes": [], "layout": {}})
            group["panes"].append(pane)
            group["layout"][pane["id"]] = rect
    else:
        spaces["AI"] = {"workspace": "AI", "panes": panes, "layout": seating(team, panes)}
    layout = {"profile": "team-" + sha256(name.encode()).hexdigest()[:20], "config_file": "config.jsonc",
              "workspaces": list(spaces.values())}
    for filename, value in (("start.jsonc", layout), ("config.jsonc", catalog)):
        outputs[filename] = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    return {key: text.encode() for key, text in outputs.items()}


def preview(store, directory, name):
    directory_document(store.path, directory)
    if not isinstance(name, str) or name not in directory["teams"]:
        raise ValueError("Choose a team from the directory.")
    folder = store.path.parent / "teams" / name
    files = profile_files(directory, name)
    catalog = Catalog.load(folder / "config.jsonc", store.root, environment(), source=files["config.jsonc"].decode())
    layout = load_layout(folder / "start.jsonc", root=store.root, source=files["start.jsonc"].decode(),
                         catalog_snapshot=catalog, allow_missing_workspaces=True, offline=True)
    spaces = {key: space for space in layout.workspaces for key in space["layout"]}
    members = [{"name": p["title"], "destination": DESTINATIONS[directory["agents"][p["title"]]["ai"]],
                "workspace": spaces[p["id"]]["name"], "rect": spaces[p["id"]]["layout"][p["id"]],
                "text": files[p["id"] + ".md"].decode()}
               for p in layout.panes]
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


def create_team(store, directory, name, revision):
    folder, files, members = preview(store, directory, name)
    before, current = store.read()
    if current != revision:
        raise TeamConflict("Directory changed. Reload before creating this team.")
    old = before.root.value
    if name in old["teams"] or directory["teams"] != (old["teams"] | {name: directory["teams"][name]}):
        raise TeamConflict("Create one new team without changing other teams.")
    if any(directory["agents"].get(n) != a for n, a in old["agents"].items()):
        raise TeamConflict("Creating a team cannot change existing agents.")
    result = store.save(directory, revision, stage=lambda _: stage_profile(store, folder, files))
    return result | {"path": str(folder / "start.jsonc"), "members": members}


def launch_team(store, name):
    from backend.control import start
    from backend.instance import Profile
    from backend.team_activation import validate_profile

    directory = store.read()[0].root.value
    folder, files, members = preview(store, directory, name)
    verify_files(store.root, folder, files)
    available = providers()
    missing = sorted({directory["agents"][m["name"]]["ai"] for m in members} - {k for k, v in available.items() if v})
    if missing:
        raise ValueError("Install or add these CLIs to PATH before launching: " + ", ".join(missing))
    layout = load_layout(folder / "start.jsonc", root=store.root)
    validate_profile(store.root, layout)
    current = store.activation()
    if current["recoveryRequired"] or current["activeTeam"] not in (None, name):
        raise TeamConflict("Stop the previous team and verify shutdown before launching this one.")
    instance = start(Profile.for_launch(store.root, layout))
    return {"port": instance.port}


def instruction_plan(store, layout, name):
    directory = store.read()[0].root.value
    files = profile_files(directory, name)
    verify_files(store.root, layout.path.parent, files)
    location = layout.catalog.location
    items = []
    for pane in layout.panes:
        member = pane["title"]
        paths = pane_workspace_paths(store.root, member, Path(pane["cwd"]), location)
        for path in paths:
            check_workspace_directory(path, location)
        destination = paths[1] / DESTINATIONS[directory["agents"][member]["ai"]]
        body = files[pane["id"] + ".md"]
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
        update(item, layout.catalog.location)
