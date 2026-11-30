"""Where the app lives and where its data lives. The app is fully portable: data sits beside it.

Moving or copying the app folder moves everything. Deleting it removes everything (when no opt-in extras such as
start-on-login were enabled). Nothing is written to the registry, AppData or the Start Menu by default.
"""

import os
import sys
from pathlib import Path

APP_NAME = "termgrid"
ENV_PREFIX = APP_NAME.upper()  # TERMGRID_PORT, TERMGRID_DATA_DIR, ...
DATA_LOCK_NAME = f".{APP_NAME}-instance.lock"


def app_root() -> Path:
    """The folder that holds the program: the exe's folder when frozen, the project folder in development."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def bundled_config_path(root: Path, stem: str) -> Path:
    """Prefer the shipped JSONC file, with JSON fallback for older installs."""
    current = root / f"{stem}.jsonc"
    legacy = root / f"{stem}.json"
    return legacy if not current.exists() and legacy.is_file() else current


def configured_profile() -> str:
    profile = os.environ.get("TERMGRID_PROFILE")
    if profile is not None:
        return profile
    return "ai" if bundled_config_path(app_root(), "ai").is_file() else "generic"


def data_root() -> Path:
    """Writable data (settings, cache, .env, logs, control file): `<app folder>/data` unless overridden."""
    override = os.environ.get(f"{ENV_PREFIX}_DATA_DIR")
    if override:
        root = Path(override)
    else:
        from backend.config_defaults import profile_defaults, resolve_app_path
        defaults = profile_defaults(configured_profile())
        root = Path(resolve_app_path(defaults['data_dir']))
    root.mkdir(parents=True, exist_ok=True)  # raises a clear OSError if the folder is read-only
    return root
