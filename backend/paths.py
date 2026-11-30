"""Where the app lives and where its data lives. The app is fully portable: data sits beside it.

Moving or copying the app folder moves everything. Deleting it removes everything (when no opt-in extras such as
start-on-login were enabled). Nothing is written to the registry, AppData or the Start Menu by default.
"""

import os
import re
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


def static_root(root: Path, environ) -> Path:
    """Locate the frontend served by this source checkout or PyInstaller bundle."""
    override = environ.get("TERMGRID_STATIC_DIR")
    if override is not None:
        return Path(override)
    return Path(getattr(sys, "_MEIPASS", root)) / "static"


def configured_profile() -> str:
    return os.environ.get("TERMGRID_PROFILE", "default")


def profile_data_dir(root: Path, profile: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", profile):
        raise ValueError("profile must be a simple name for its data directory")
    if os.name == "nt":
        profile = profile.lower()
        if re.fullmatch(r"con|prn|aux|nul|com[1-9]|lpt[1-9]", profile):
            raise ValueError(f"Invalid Windows profile directory name: {profile}")
    return root / "data" / profile


def configured_layout_path() -> Path:
    selected = os.environ.get("TERMGRID_INSTANCE_CONFIG")
    return Path(selected).resolve() if selected else bundled_config_path(app_root(), configured_profile())
