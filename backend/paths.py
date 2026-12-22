"""Where the app lives and where its data lives. The app is fully portable: data sits beside it.

Moving or copying the app folder moves everything. Deleting it removes everything (when no opt-in extras such as
start-on-login were enabled). Nothing is written to the registry, AppData or the Start Menu by default.
"""

import logging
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


INSTALL_ROOT = app_root()
STATIC_ROOT = static_root(INSTALL_ROOT, os.environ)


def configured_profile() -> str:
    return os.environ.get("TERMGRID_PROFILE", "default")


def runtime_dir(root: Path) -> Path:
    return root / "logs" / "runtime"


def profile_data_dir(root: Path, profile: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", profile):
        raise ValueError("profile must be a simple name for its data directory")
    if os.name == "nt":
        profile = profile.lower()
        if re.fullmatch(r"con|prn|aux|nul|com[1-9]|lpt[1-9]", profile):
            raise ValueError(f"Invalid Windows profile directory name: {profile}")
    return runtime_dir(root) / profile


def layouts_dir(root: Path) -> Path:
    return root / "config" / "layouts"


def _checked_layout_exists(root: Path, path: Path, *, directory=False) -> bool:
    """Check each component without following symbolic links or Windows junctions."""
    if path.is_relative_to(root.parent / "profiles") and ".." not in path.parts:
        root = root.parent
    if not path.is_relative_to(root) or ".." in path.parts:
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
        if current == path and not directory:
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


def logs_dir(root: Path, profile: str | None = None) -> Path:
    logs = root / "logs"
    return logs if profile is None else logs / profile_data_dir(root, profile).name


def runtime_log_path(root: Path, name: str, profile: str | None = None) -> Path:
    return logs_dir(root, profile) / name


def open_runtime_log(path, mode="a", **kwargs):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        return path.open(mode, **kwargs)
    except OSError as exc:
        logging.getLogger(__name__).warning("Could not open %s (%s)", path, type(exc).__name__)
        return open(os.devnull, mode, **kwargs)


def select_layout(root: Path, selected=None, *, base=None) -> Path:
    """Use explicit paths literally and choose the personal or shipped default only on implicit launch."""
    root = Path(root).resolve()
    if selected is None:
        selected = os.environ.get("TERMGRID_INSTANCE_CONFIG")
        if selected:
            selected = Path.cwd() / selected
        else:
            profile = profile_data_dir(root, configured_profile()).name
            if profile == "default":
                personal = personal_default_layout(root)
                return personal if personal.is_file() else shipped_default_layout(root)
            return _checked_default(root, f"{profile}.jsonc")

    requested = (Path(base) if base else Path.cwd()) / selected
    path = Path(os.path.abspath(requested))
    # Canonicalize alternate app-root spellings without following junctions below it.
    if not path.is_relative_to(root) and not path.is_relative_to(root.parent / "profiles"):
        for parent in path.parents:
            if parent.resolve() == root:
                path = root / path.relative_to(parent)
                break
        else:
            return requested.resolve()
    if ".." in requested.parts and requested.resolve() != path:
        raise ValueError(f"{requested}: redirected or escaping layout path")
    _checked_layout_exists(root, path)
    return path


def configured_layout_path() -> Path:
    return select_layout(app_root())


def resolve_catalog_path(root: Path, requested: Path) -> Path:
    path = requested.resolve()
    shared = shared_defaults_path(root)
    if path == shared and Path(os.path.abspath(requested)) != shared:
        raise ValueError(f"{requested}: redirected path to the built-in template catalog")
    return path


def layout_catalog_path(root: Path, layout: Path, selector: str) -> Path:
    return resolve_catalog_path(root, layout.parent / selector)


def team_folder(root, name, identity):
    if not re.fullmatch(r"team-[0-9a-f]{20}", identity) or not name or Path(name).name != name:
        raise ValueError("Invalid team folder name or profile ID")
    return root.parent / "profiles" / f"{name} [{identity}]" / "TermGrid"


def managed_team(root, path):
    base = root.parent / "profiles"
    if not path.is_relative_to(base):
        return None
    if (path.parent.parent.parent != base or path.parent.name != "TermGrid"
            or path.name.casefold() != "start.jsonc"):
        raise ValueError(f"Invalid DTU team launch path: {path}")
    match = re.fullmatch(r"(.+) \[team-[0-9a-f]{20}\]", path.parent.parent.name)
    if not match:
        raise ValueError(f"Missing team ID in profile directory: {path.parent}")
    return match[1]
