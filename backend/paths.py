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
SHIPPED_LAYOUTS = ("default.jsonc", "derek.jsonc")
DIAGNOSTICS_LOG = "diagnostics.jsonl"
PARSER_DIAGNOSTICS_LOG = "screen-parser.jsonl"


def app_root() -> Path:
    """The folder that holds the program: the exe's folder when frozen, the project folder in development."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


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


def layouts_dir(root: Path) -> Path:
    return root / "config" / "layouts"


def legacy_layout_for(root: Path, current: Path) -> Path | None:
    if current.parent == layouts_dir(root) and os.path.normcase(current.name) in SHIPPED_LAYOUTS:
        return root / current.name
    return None


def logs_dir(root: Path, profile: str | None = None) -> Path:
    logs = root / "data" / "logs"
    return logs if profile is None else logs / profile_data_dir(root, profile).name


def runtime_log_path(root: Path, name: str, profile: str | None = None) -> Path:
    """Keep appending to deferred legacy logs until they can be relocated."""
    current = logs_dir(root, profile) / name
    legacy_dir = root / "data" if profile is None else profile_data_dir(root, profile)
    legacy = legacy_dir / name
    try:
        if current.exists():
            return current
    except OSError:
        return current
    try:
        return legacy if legacy.is_file() else current
    except OSError:
        return legacy


def select_layout(root: Path, selected=None, *, base=None, migrate=False) -> Path:
    """Resolve known shipped paths and keep other explicit paths relative to the caller."""
    if selected is None:
        override = os.environ.get("TERMGRID_INSTANCE_CONFIG")
        selected = Path(override).resolve() if override else root / f"{configured_profile()}.jsonc"
    path = Path(selected)
    if os.fspath(selected) == path.name and os.path.normcase(path.name) in SHIPPED_LAYOUTS:
        path = root / path.name
    path = ((Path(base) if base else Path.cwd()) / path).resolve()
    name = os.path.normcase(path.name)
    if path.parent == root and name in ("generic.json", "generic.jsonc") and not path.exists():
        path = root / "default.jsonc"
        name = path.name
    if name not in SHIPPED_LAYOUTS or path.parent not in (root, layouts_dir(root)):
        return path
    old = root / name
    current = layouts_dir(root) / name
    if migrate:
        from backend.path_migration import migrate_files

        migrate_files(root, [(old, current)], report_conflicts=True)
    return current if current.exists() or not old.exists() else old


def configured_layout_path() -> Path:
    return select_layout(app_root())


def layout_catalog_path(root: Path, layout: Path, selector: str) -> Path:
    path = (layout.parent / selector).resolve()
    # A legacy layout was rooted at the app directory before its bytes were moved.
    if layout.parent == layouts_dir(root) and layout.name in SHIPPED_LAYOUTS and not path.exists():
        legacy = (root / selector).resolve()
        if legacy.is_file():
            return legacy
    return path
