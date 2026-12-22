"""Retain complete DTU profile folders for seven days after deletion."""

import logging
import re
import shutil
from datetime import datetime, timedelta, timezone

from backend.organization import TeamConflict
from backend.paths import _checked_layout_exists


STAMP = "%Y-%m-%dT%H%M%S.%fZ"
DELETED = re.compile(r".+ \[team-[0-9a-f]{20}\]\.deleted_([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{6}\.[0-9]{6}Z)")


def move_profile(root, folder, stamp, *, restore=False):
    archived = folder.with_name(f"{folder.name}.deleted_{stamp}")
    if not DELETED.fullmatch(archived.name):
        raise TeamConflict("Invalid deleted profile name.")
    source, target = (archived, folder) if restore else (folder, archived)
    for path in (source, target):
        _checked_layout_exists(root, path, directory=True)
    if source.exists():
        if target.exists():
            raise TeamConflict(f"Cannot overwrite existing profile at {target}.")
        source.rename(target)


def purge_deleted(root, now=None):
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=7)
    base = root.parent / "profiles"
    try:
        if not _checked_layout_exists(root, base, directory=True):
            return
        folders = list(base.iterdir())
    except FileNotFoundError:
        return
    except (OSError, ValueError):
        logging.warning("Cannot inspect profiles at %s", base, exc_info=True)
        return
    for folder in folders:
        match = DELETED.fullmatch(folder.name)
        if not match:
            continue
        try:
            deleted = datetime.strptime(match[1], STAMP).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if deleted < cutoff:
            try:
                if _checked_layout_exists(root, folder, directory=True):
                    shutil.rmtree(folder)
            except (OSError, ValueError):
                logging.warning("Cannot purge deleted profile %s", folder, exc_info=True)
