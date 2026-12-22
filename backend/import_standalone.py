"""Bootstrap a fresh bundled installation from the sibling TermGrid registry."""

import sys
from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path

from backend.import_settings import import_settings
from backend.jsonc import Document, patch
from backend.pane_instructions import regular_file_bytes
from backend.paths import app_root
from backend.team_activation import validate_profile
from backend.team_config import validate_directory
from backend.team_profiles import CompiledTeamProfile, offline_layout, stage_profile
from backend.team_store import TeamStore


def relocate(value, source, target):
    """Adjust application-owned paths only. Leave team prose and outside projects alone."""
    if isinstance(value, dict):
        return {key: relocate(item, source, target) for key, item in value.items()}
    if isinstance(value, list):
        return [relocate(item, source, target) for item in value]
    if not isinstance(value, str) or not Path(value).is_absolute():
        return value
    path = Path(value)
    for component in ("TermGrid", "aiChat", "Temp"):
        old = source.parent / component
        if path.is_relative_to(old) and ".." not in path.parts:
            return str(target.parent / component / path.relative_to(old))
    return value


def import_profiles(source, target, *, include_rules=True):
    original, bundled = TeamStore(source), TeamStore(target)
    names = _import_registry(original, bundled, include_rules)
    if bundled.path.exists() and original.path.exists():
        with bundled.transaction():
            if names or not (bundled.root / "config/state/.standalone-settings-v1").exists():
                # Also upgrade installations bootstrapped before preferences were imported.
                common = bundled.read()[0].root.value["teams"].keys() & original.read()[0].root.value["teams"].keys()
                import_settings(original.root, bundled.root, sorted(common))
    return names


def _import_registry(original, bundled, include_rules):
    if bundled.path.exists() or not original.path.exists():
        return []
    document, revision = original.read()
    directory = deepcopy(document.root.value)
    teams = list(directory["teams"].values())
    projects = list(directory.get("projects", []))
    for agent in directory["agents"].values():
        projects.extend(agent.get("archivedProjects", []))
        if "archivedTeam" in agent:
            teams.append(agent["archivedTeam"])
    for team in teams:
        if "imported" in team:
            team["imported"] = relocate(team["imported"], original.root, bundled.root)
    for project in projects:
        project["path"] = relocate(project["path"], original.root, bundled.root)
    candidate = validate_directory(Document(bundled.path, patch(document, directory)))
    names = list(directory["teams"])
    if not names:
        return []
    # The shared catalogue resolves ${APP} at the destination. Regenerate all
    # managed files, including instruction text, exactly as Team Builder does.
    with bundled.transaction(), ExitStack() as staged:
        if bundled.read()[1] != "new":
            return []
        for name in names:
            folder = bundled.profile_folder(name, directory)
            profile = CompiledTeamProfile(directory, name)
            files = dict(profile.files)
            if include_rules:
                source = original.profile_folder(name)
                if not source.exists():
                    source = original.root / "config/teams" / name
                rules = regular_file_bytes(source / "rules.txt")
                if rules is not None:
                    files["rules.txt"] = rules
            layout = offline_layout(bundled, folder, files)
            validate_profile(bundled.root, layout, directory=directory)
            staged.enter_context(stage_profile(bundled, folder, files))
            profile.verify(bundled, folder)
        if original.read()[1] != revision:
            raise RuntimeError("Standalone teams changed during import. Close Team Builder and retry.")
        bundled.repository.replace(candidate, "new")
    return names


if __name__ == "__main__":
    root = app_root()
    source = root.parent.parent / "TermGrid"
    if sys.argv[1:]:
        with TeamStore(root).transaction():
            import_settings(source, root, sys.argv[1:])
    else:
        import_profiles(source, root)
