"""Where the app lives and where its data lives. The app is fully portable: data sits beside it.

Moving or copying the app folder moves everything. Deleting it removes everything (when no opt-in extras such as
start-on-login were enabled). Nothing is written to the registry, AppData or the Start Menu by default.
"""

import os
import re
import stat
import sys
from pathlib import Path

APP_NAME = "termgrid"
ENV_PREFIX = APP_NAME.upper()  # TERMGRID_PORT, TERMGRID_DATA_DIR, ...
DATA_LOCK_NAME = f".{APP_NAME}-instance.lock"
DEFAULT_LAYOUT = "default.jsonc"
DEFAULT_TEMPLATE = "default.template.jsonc"
PERSONAL_DEFAULT_LAYOUT = "default.local.jsonc"
BARE_LAYOUT_ALIASES = (DEFAULT_LAYOUT, "derek.jsonc")
LEGACY_LAYOUTS = (*BARE_LAYOUT_ALIASES, "dchatroom.jsonc")
LEGACY_GENERIC_LAYOUTS = ("generic.json", "generic.jsonc")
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


def _checked_layout_exists(root: Path, path: Path) -> bool:
    """Check each component without following symbolic links or Windows junctions."""
    if not path.is_relative_to(root):
        raise ValueError(f"{path}: layout path escapes {root}")
    current = root
    for part in path.relative_to(root).parts:
        current /= part
        try:
            info = current.lstat()
        except FileNotFoundError:
            return False
        except OSError as exc:
            raise ValueError(f"{current}: could not inspect layout path ({exc})") from exc
        if (stat.S_ISLNK(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError(f"{current}: redirected layout path (symbolic link or reparse point)")
        if current == path:
            if not stat.S_ISREG(info.st_mode):
                raise ValueError(f"{current}: expected a regular layout file")
        elif not stat.S_ISDIR(info.st_mode):
            raise ValueError(f"{current}: expected a layout directory")
    return True


def _checked_default(root: Path, name: str) -> Path:
    root = Path(root).resolve()
    path = layouts_dir(root) / name
    _checked_layout_exists(root, path)
    return path


def shipped_default_layout(root: Path) -> Path:
    root = Path(root).resolve()
    path = root / "config" / DEFAULT_LAYOUT
    _checked_layout_exists(root, path)
    return path


def shared_defaults_path(root: Path) -> Path:
    return root / "config" / DEFAULT_TEMPLATE


def checked_shared_defaults_path(root: Path) -> Path:
    path = shared_defaults_path(root)
    _checked_layout_exists(root, path)
    return path


def personal_default_layout(root: Path) -> Path:
    return _checked_default(root, PERSONAL_DEFAULT_LAYOUT)


def legacy_layout_for(root: Path, current: Path) -> Path | None:
    name = os.path.normcase(current.name)
    if current.parent == layouts_dir(root) and name in LEGACY_LAYOUTS:
        return root / name
    return None


def shipped_default_predecessors(root: Path, current: Path) -> tuple[Path, ...]:
    if current == layouts_dir(root) / PERSONAL_DEFAULT_LAYOUT:
        return root / "config" / DEFAULT_LAYOUT, layouts_dir(root) / DEFAULT_LAYOUT
    return ()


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


def _select_named_layout(root: Path, name: str, requested: Path) -> Path:
    old = root / name
    current = layouts_dir(root) / name
    old_exists = _checked_layout_exists(root, old)
    current_exists = _checked_layout_exists(root, current)
    if old_exists and current_exists:
        raise ValueError(f"Conflicting layout paths: {old} and {current}. Both files exist.")
    if old_exists:
        return old
    if name == DEFAULT_LAYOUT and (requested != current or not current_exists):
        shipped = shipped_default_layout(root)
        if not current_exists or shipped.is_file():
            return shipped
    return current


def _canonical_named_layout(root: Path, path: Path) -> Path | None:
    """Resolve alternate spellings of the app root before checking its children."""
    name = os.path.normcase(path.name)
    parent = path.parent
    if name in (*LEGACY_LAYOUTS, PERSONAL_DEFAULT_LAYOUT):
        if Path(parent.parent.name, parent.name) == Path("config", "layouts"):
            # Leave config/layouts unresolved so their junctions remain visible.
            if parent.parent.parent.resolve() == root:
                return layouts_dir(root) / name
    if name == DEFAULT_LAYOUT and Path(parent.name) == Path("config") and parent.parent.resolve() == root:
        return root / "config" / name
    if name in (*LEGACY_LAYOUTS, *LEGACY_GENERIC_LAYOUTS) and parent.resolve() == root:
        return root / name
    return None


def select_layout(root: Path, selected=None, *, base=None, migrate=False) -> Path:
    """Select a layout without moving its bytes. Keep migrate for launch callers."""
    root = Path(root).resolve()
    implicit_default = False
    if selected is None:
        override = os.environ.get("TERMGRID_INSTANCE_CONFIG")
        if override:
            selected = Path.cwd() / override
        else:
            profile = profile_data_dir(root, configured_profile()).name
            selected = root / f"{profile}.jsonc"
            implicit_default = profile == "default"
    path = Path(selected)
    if os.fspath(selected) == path.name and os.path.normcase(path.name) in BARE_LAYOUT_ALIASES:
        path = root / path.name
    requested = (Path(base) if base else Path.cwd()) / path
    path = _canonical_named_layout(root, Path(os.path.abspath(requested)))
    if path is None:
        return requested.resolve()
    if ".." in requested.parts and requested.resolve() != path:
        raise ValueError(f"{requested}: redirected or escaping layout path")

    name = path.name
    if path == root / "config" / DEFAULT_LAYOUT:
        return shipped_default_layout(root)
    if name in LEGACY_GENERIC_LAYOUTS:
        if _checked_layout_exists(root, path):
            return path
        name = DEFAULT_LAYOUT
    if name == PERSONAL_DEFAULT_LAYOUT:
        return personal_default_layout(root)

    chosen = _select_named_layout(root, name, path)
    if implicit_default:
        personal = layouts_dir(root) / PERSONAL_DEFAULT_LAYOUT
        if _checked_layout_exists(root, personal):
            return personal
    return chosen


def configured_layout_path() -> Path:
    return select_layout(app_root())


def resolve_catalog_path(root: Path, requested: Path) -> Path:
    path = requested.resolve()
    shared = shared_defaults_path(root)
    if path == shared and Path(os.path.abspath(requested)) != shared:
        raise ValueError(f"{requested}: redirected path to the built-in template catalog")
    return path


def layout_catalog_path(root: Path, layout: Path, selector: str) -> Path:
    path = resolve_catalog_path(root, layout.parent / selector)
    # A legacy layout was rooted at the app directory before its bytes were moved.
    if (layout.parent == layouts_dir(root)
            and os.path.normcase(layout.name) in BARE_LAYOUT_ALIASES and not path.exists()):
        legacy = resolve_catalog_path(root, root / selector)
        if legacy.is_file():
            return legacy
    return path
