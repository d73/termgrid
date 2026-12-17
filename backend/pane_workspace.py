"""Validate role names and workspace locations before filesystem access."""

import ntpath
import re
from pathlib import PureWindowsPath
from stat import FILE_ATTRIBUTE_REPARSE_POINT, S_ISDIR, S_ISLNK

from backend.config_expansion import EnvironmentText
from backend.config_fields import scratch_directory

ROLE_STEM = re.compile(r"[A-Za-z][A-Za-z0-9_-]*\Z")
WORKER_TITLE_ALIAS = re.compile(r"Worker[1-8]\Z")


def reserved_windows_name(name):
    is_reserved = getattr(ntpath, "isreserved", None)
    return is_reserved(name) if is_reserved else PureWindowsPath(name).is_reserved()


def valid_role_stem(stem):
    return (ROLE_STEM.fullmatch(stem) is not None and stem.casefold() != "rules"
            and not reserved_windows_name(f"{stem}.md"))


def pane_job_title(location):
    if location is None:
        return None
    value = location.text()
    if not valid_role_stem(value) or WORKER_TITLE_ALIAS.fullmatch(value):
        raise location.error("job_title must be a safe role Markdown stem outside the reserved Worker1–Worker8 aliases")
    return location


def workspace_name(name, generation, location):
    if generation is None:
        return name
    if not isinstance(generation, str) or not re.fullmatch("[a-f0-9]{24}", generation):
        raise location.error("invalid workspace generation")
    return f"{name}.generation-{generation}"


def pane_workspace_paths(root, name, cwd, location, generation=None):
    if (reserved_windows_name(name) or name in {".", ".."} or name.endswith((" ", "."))
            or any(char in name for char in '<>:"/\\|?*')
            or name.casefold() == "scratch" or ".generation-" in name.casefold() or "\x7f" in name):
        shown = "(expanded environment value)" if isinstance(name, EnvironmentText) else repr(name)
        raise location.error(f"invalid pane workspace folder name: {shown}")
    temp_root = root.parent / "Temp"
    name = workspace_name(name, generation, location)
    workspace = temp_root / name
    if cwd != workspace:
        shown = "(expanded environment value)" if isinstance(name, EnvironmentText) else workspace
        raise location.error(f"pane workspace must use {shown}")
    scratch_root = temp_root / "Scratch"
    return temp_root, workspace, scratch_root, scratch_directory(root, name)


def check_workspace_directory(path, location, *, create=False):
    if create:
        try:
            path.mkdir(exist_ok=True)
        except OSError as exc:
            raise location.error(f"could not create pane workspace directory {path}: {exc}") from exc
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
        raise location.error(f"pane workspace directory cannot be a symlink or junction: {path}")
    if not S_ISDIR(info.st_mode):
        raise location.error(f"working directory is not a directory: {path}")
    if path.resolve() != path:
        raise location.error(f"pane workspace directory cannot use a filesystem alias: {path}")
    return True
