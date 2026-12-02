"""Move known files at startup without replacing an existing destination."""

import os

from backend.paths import APP_NAME, DIAGNOSTICS_LOG, PARSER_DIAGNOSTICS_LOG, logs_dir, profile_data_dir


def move_if_available(old, destination):
    if not old.is_file() or destination.exists():
        return False
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        if os.name == "nt":
            old.rename(destination)  # Windows rename fails if the destination exists.
        else:
            destination.hardlink_to(old)
    except (FileExistsError, FileNotFoundError):
        return False
    if os.name != "nt":
        old.unlink()
    return True


def migrate_files(root, moves, *, with_rotation=()):
    moved = []
    try:
        for old, destination in moves:
            if not move_if_available(old, destination):
                continue
            moved.append((old, destination))
            if old.name in with_rotation:
                previous = old.with_name(old.name + ".1")
                previous_destination = destination.with_name(destination.name + ".1")
                if move_if_available(previous, previous_destination):
                    moved.append((previous, previous_destination))
    finally:
        if moved:
            log_dir = logs_dir(root)
            log_dir.mkdir(parents=True, exist_ok=True)
            with (log_dir / "launcher.log").open("a", encoding="utf-8") as log:
                for old, destination in moved:
                    print(f"Moved {old} to {destination}", file=log)


def migrate_logs(root, profile=None):
    data = root / "data"
    if profile is None:
        names = ("launcher-support.log", "launcher.log", "setup.log", f"{APP_NAME}.log")
        moves = [(data / name, logs_dir(root) / name) for name in names]
        moves.append((root / "debug.log", logs_dir(root) / "debug.log"))
        migrate_files(root, moves)
        return

    old = profile_data_dir(root, profile)
    destination = logs_dir(root, profile)
    diagnostics = (DIAGNOSTICS_LOG, PARSER_DIAGNOSTICS_LOG)
    moves = [(old / name, destination / name) for name in ("launcher.log", f"{APP_NAME}.log", *diagnostics)]
    migrate_files(root, moves, with_rotation=diagnostics)
