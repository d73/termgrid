"""Coordinate standalone and managed instruction checks and publication."""

from pathlib import Path

from backend.layout_config import load_layout
from backend.pane_instructions import plan, save_backup, update
from backend.paths import managed_team
from backend.team_activation import validate_profile
from backend.team_profiles import instruction_plan
from backend.team_store import TeamStore


def sync_instructions(path, root, *, check=False):
    layout = load_layout(path, root=root, allow_missing_workspaces=True)
    if managed_team(Path(root).resolve(), layout.path) is not None:
        if not check:
            raise ValueError("Managed team instructions can only be published during activation.")
        items = instruction_plan(TeamStore(root), layout, validate_profile(Path(root).resolve(), layout))
    else:
        items = plan(layout)
    if check:
        drift = False
        for item in items:
            if item.backup:
                print(f"Protected instruction differs: {item.destination}\nBackup on sync: {item.backup}")
            elif item.previous != item.desired:
                state = "Missing" if item.previous is None else "Outdated"
                print(f"{state} instruction: {item.destination}")
            elif not item.paths[-1].is_dir():
                print(f"Missing scratch directory: {item.paths[-1]}")
            else:
                continue
            drift = True
        return 3 if drift else 0

    protected = [item for item in items if item.backup]
    if protected:
        for item in protected:
            save_backup(item, layout.catalog.location)
        return 1

    for item in items:
        update(item, layout.catalog.location)
    return 0
