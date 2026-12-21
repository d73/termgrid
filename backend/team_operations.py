"""Check a saved team before starting or switching sessions."""

from backend import team_profiles
from backend.layout_config import load_layout
from backend.team_activation import check_sessions, validate_profile
from backend.team_profiles import CompiledTeamProfile


def preflight_team(store, name, *, switching=False):
    directory = store.read()[0].root.value
    profile = CompiledTeamProfile(directory, name)
    folder = store.profile_folder(name)
    active = profile.generator.team.launch_roster()
    # A switch disconnects the local sessions before TeamLease checks again.
    if not switching:
        check_sessions(store, active)
    profile.verify(store, folder)
    available = team_profiles.providers()
    required = {directory["agents"][member]["ai"] for member in active}
    missing = sorted(required - {k for k, v in available.items() if v})
    if missing:
        raise ValueError("Install or add these CLIs to PATH before launching: " + ", ".join(missing))
    layout = load_layout(folder / "start.jsonc", root=store.root)
    validate_profile(store.root, layout, directory=directory)
    # Recheck disk contents after loading the layout, using the same compiled bytes.
    profile.instruction_plan(store, layout)
    return layout
