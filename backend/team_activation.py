"""One managed service at a time, from before startup hooks through verified shutdown."""

import json
from contextlib import closing
from time import monotonic

from backend.instance_lock import InstanceBusy, InstanceLock
from backend.state_io import write_bytes
from backend.team_config import PROVIDERS, active_members, generation_for, name_key
from backend.team_store import TeamConflict, TeamStore


def check_sessions(store, names):
    """Check running standalone profiles as well as the managed activation lock."""
    from backend.instance import live_records

    wanted = {name_key(name) for name in names}
    if not wanted or not store.data.exists():
        return
    for profile in store.data.iterdir():
        if not profile.is_dir() or profile.resolve() != profile:
            continue
        for instance in live_records(profile, monotonic() + 2):
            sessions = instance.request("team-sessions").get("panes")
            if not isinstance(sessions, list):
                raise TeamConflict("Could not verify running sessions. Check other TermGrid windows.")
            for pane in sessions:
                if name_key(pane["name"]) in wanted and pane["status"] not in {"stopped", "exited"}:
                    raise TeamConflict(f"Stop the running {pane['name']} pane before continuing.")


def managed_team(root, path):
    base = root / "config" / "teams"
    if path.parent.parent != base or path.name.casefold() != "start.jsonc":
        return None
    return path.parent.name


def _setting(options, flag):
    values = []
    for i, arg in enumerate(options):
        if arg == flag:
            if i + 1 == len(options):
                raise ValueError(f"Missing value for {flag}")
            values.append(options[i + 1])
        elif arg.startswith(flag + "="):
            values.append(arg.split("=", 1)[1])
    return values


def launch_roster(directory, name):
    if not directory["teams"][name]["members"]:
        raise TeamConflict("Add a member to this team before launching.")
    members = active_members(directory, name)
    if not members:
        raise TeamConflict("All members are on leave. Return a member before launching.")
    return members


def validate_profile(root, layout):
    folder = managed_team(root, layout.path)
    if folder is None:
        return None
    directory = TeamStore(root).read()[0].root.value
    name = next((n for n in directory["teams"] if name_key(n) == name_key(folder)), None)
    if name is None:
        raise ValueError(f"Unknown managed team {folder!r}. Regenerate the launch profile.")
    members = directory["teams"][name]["members"]
    agents = directory["agents"]
    expected = set(launch_roster(directory, name))
    panes = {p["title"]: p for p in layout.panes if p["kind"] != "shell"}
    if expected != panes.keys():
        mismatch = ", ".join(sorted(expected ^ panes.keys()))
        raise ValueError(f"Stale roster for {name!r}. Check membership and leave status for {mismatch}.")
    for member, pane in panes.items():
        if pane.get("workspaceGeneration") != generation_for(agents, member):
            raise ValueError(f"Stale workspace for {member!r}. Reopen the team before launch.")
        agent = agents[member]
        role = members[member]["jobTitle"]
        args = pane["command"][2:]
        prefix = [PROVIDERS[agent["ai"]], "--name", member, "--role", role, "--inherit-cwd"]
        if pane.get("job_title") != role or args[:len(prefix)] != prefix or args.count("--") > 1:
            raise ValueError(f"Stale provider or role for {member!r}. Regenerate the launch profile.")
        options = args[args.index("--") + 1:] if "--" in args else []
        models = _setting(options, "--model")
        if models != ([agent["model"]] if "model" in agent else []):
            raise ValueError(f"Stale model for {member!r}. Regenerate the launch profile.")
        if agent["ai"] == "codex":
            efforts = [arg.split("=", 1)[1].strip('"') for arg in _setting(options, "--config")
                       if arg.startswith("model_reasoning_effort=")]
        else:
            efforts = _setting(options, "--effort")
        if efforts != ([agent["effort"]] if "effort" in agent else []):
            raise ValueError(f"Stale effort for {member!r}. Regenerate the launch profile.")
    return name


class TeamLease:
    def __init__(self, root):
        self.store = TeamStore(root)
        self.lock = None

    def acquire(self, layout, *, project=None):
        store = self.store
        if managed_team(store.root, layout.path) is None:
            if project is not None:
                raise TeamConflict("Projects require a managed team.")
            return
        with store.transaction():
            if store.owner.exists():
                active = store.activation()["activeTeam"]
                if active is None:
                    raise TeamConflict(f"Verify the previous team's sessions stopped before clearing {store.owner}.")
                raise TeamConflict(f"Stop team {active!r} before launching another team.")
            name = validate_profile(store.root, layout)
            check_sessions(store, [p["title"] for p in layout.panes if p["kind"] != "shell"])
            if project is not None:
                from backend.team_projects import verify_project
                verify_project(store, name, project)
            try:
                lock = InstanceLock(store.activation_lock, {"team": name})
            except InstanceBusy as exc:
                raise TeamConflict("Another managed team is starting or stopping.") from exc
            try:
                if getattr(layout, "profile", "").startswith("team-"):
                    from backend.team_profiles import publish_instructions
                    publish_instructions(store, layout, name)
                write_bytes(store.owner, json.dumps({"team": name}).encode(), replace=False)
            except BaseException:
                lock.close()
                raise
            self.lock = lock

    def release(self, panes):
        if self.lock is None:
            return
        lock, self.lock = self.lock, None
        with closing(lock):
            if any(p.process is not None and p.process.isalive() for p in panes):
                raise TeamConflict("Team sessions are still running. Activation blocked until exit is verified.")
            self.store.owner.unlink()
