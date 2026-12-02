"""Move known files at startup without replacing an existing destination."""

import logging
import os

from backend.paths import (
    APP_NAME,
    DIAGNOSTICS_LOG,
    PARSER_DIAGNOSTICS_LOG,
    logs_dir,
    profile_data_dir,
    runtime_log_path,
)

logger = logging.getLogger(__name__)


def open_runtime_log(path, mode="a", **kwargs):
    """Keep startup working even if a deferred log also denies writes."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        return path.open(mode, **kwargs)
    except OSError as exc:
        logger.warning("Could not open %s (%s)", path, type(exc).__name__)
        return open(os.devnull, mode, **kwargs)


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


def migrate_files(root, moves, *, with_rotation=(), report_conflicts=False):
    notes = []

    def attempt(old, destination):
        try:
            moved = move_if_available(old, destination)
            if report_conflicts and not moved and old.is_file() and destination.exists():
                notes.append(f"Kept both {old} and {destination}")
        except OSError as exc:
            notes.append(f"Could not move {old} to {destination} ({type(exc).__name__})")
            return None
        if moved:
            notes.append(f"Moved {old} to {destination}")
        return moved

    try:
        for old, destination in moves:
            if attempt(old, destination) and old.name in with_rotation:
                previous = old.with_name(old.name + ".1")
                previous_destination = destination.with_name(destination.name + ".1")
                if attempt(previous, previous_destination) is None:
                    # Keep the base available at the old path so the pair can be retried.
                    attempt(destination, old)
    finally:
        if notes:
            try:
                log_path = runtime_log_path(root, "launcher.log")
                log_path.parent.mkdir(parents=True, exist_ok=True)
                with log_path.open("a", encoding="utf-8") as log:
                    for note in notes:
                        print(note, file=log)
            except OSError:
                for note in notes:
                    logger.warning("%s", note)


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
