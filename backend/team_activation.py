"""One managed service per profile, from before startup hooks through verified shutdown."""

import json
import os
from contextlib import closing
from time import monotonic

from backend.instance_lock import InstanceBusy, InstanceLock
from backend.organization import Organization
from backend.paths import managed_team
from backend.state_io import write_bytes
from backend.team_config import generation_for, name_key
from backend.team_providers import PROVIDERS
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


def validate_profile(root, layout, *, directory=None):
    folder = managed_team(root, layout.path)
    if folder is None:
        return None
    if directory is None:
        directory = TeamStore(root).read()[0].object_value()
    name = next((n for n in directory["teams"] if name_key(n) == name_key(folder)), None)
    if name is None:
        raise ValueError(f"Unknown managed team {folder!r}. Regenerate the launch profile.")
    if layout.path.parent != TeamStore(root).profile_folder(name, directory):
        raise ValueError("The profile folder does not match the registered team ID.")
    members = directory["teams"][name]["members"]
    agents = directory["agents"]
    expected = set(Organization(directory).team(name).launch_roster())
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
        provider = PROVIDERS[agent["ai"]]
        if pane.get("managedAgent") != agent["ai"]:
            raise ValueError(f"Stale runtime for {member!r}. Regenerate the launch profile.")
        prefix = [provider.wrapper, "--name", member, "--role", role, "--inherit-cwd"]
        if pane.get("job_title") != role or args[:len(prefix)] != prefix or args.count("--") > 1:
            raise ValueError(f"Stale provider or role for {member!r}. Regenerate the launch profile.")
        options = args[args.index("--") + 1:] if "--" in args else []
        provider.validate_options(member, agent, options)
    return name


class TeamLease:
    def __init__(self, root):
        self.store = TeamStore(root)
        self.meeting_space = None
        self.lock = None

    def acquire(self, layout, *, project=None):
        store = self.store
        if managed_team(store.root, layout.path) is None:
            if project is not None:
                raise TeamConflict("Projects require a managed team.")
            return
        with store.transaction():
            directory = store.read()[0].object_value()
            name = validate_profile(store.root, layout, directory=directory)
            self.meeting_space = directory["teams"][name].get("meetingSpace")
            state = store.activation()
            if name in state["activeTeams"]:
                raise TeamConflict(f"Team {name!r} is already running.")
            if name in state["recoveryTeams"]:
                store.repair_abandoned([name])
                if name in store.activation()["recoveryTeams"]:
                    raise TeamConflict(f"Verify the previous shutdown of {name!r} before relaunching.")
            self.owner, lock_path = store.lease_paths(name)
            check_sessions(store, [p["title"] for p in layout.panes if p["kind"] != "shell"])
            if project is not None:
                from backend.team_projects import verify_project
                verify_project(store, name, project)
            try:
                lock = InstanceLock(lock_path, {"team": name})
            except InstanceBusy as exc:
                raise TeamConflict("Another managed team is starting or stopping.") from exc
            try:
                if getattr(layout, "profile", "").startswith("team-"):
                    from backend.team_profiles import publish_instructions
                    publish_instructions(store, layout, name)
                write_bytes(self.owner, json.dumps({"team": name, "pid": os.getpid()}).encode(), replace=False)
            except BaseException:
                lock.close()
                raise
            self.meeting_team = name
            self.lock = lock

    def release(self, panes):
        if self.lock is None:
            return
        lock, self.lock = self.lock, None
        with closing(lock):
            if any(p.process is not None and p.process.isalive() for p in panes):
                write_bytes(self.owner, json.dumps({"team": self.meeting_team, "livePanes": True}).encode())
                raise TeamConflict("Team sessions are still running. Activation blocked until exit is verified.")
            self.owner.unlink()
