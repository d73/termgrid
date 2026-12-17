"""Opt-in cleanup of directories created for a particular local agent."""

import _winapi
import json
from hashlib import sha256
from stat import FILE_ATTRIBUTE_READONLY, FILE_ATTRIBUTE_REPARSE_POINT, S_ISDIR, S_ISREG
from typing import NotRequired, TypedDict

from backend.pane_instructions import regular_file_bytes
from backend.pane_workspace import check_workspace_directory, workspace_name
from backend.state_io import write_bytes


class FolderReview(TypedDict):
    path: str
    keep: NotRequired[str]
    fingerprint: NotRequired[str]
    files: NotRequired[int]
    deleted: NotRequired[bool]


MARKER = ".termgrid-agent.json"
DELETE_ACCESS = 0x10000
SHARE_READ_WRITE_DELETE = 7
OPEN_DIRECTORY_OR_REPARSE_POINT = 0x02000000 | 0x00200000


def _ownership(root, path):
    info = path.lstat()
    return json.dumps([str(root), str(path), info.st_dev, info.st_ino]).encode()


def prepare_folders(root, paths, location):
    for index, path in enumerate(paths):
        if check_workspace_directory(path, location):
            continue
        try:
            path.mkdir()
        except FileExistsError:
            check_workspace_directory(path, location)
        else:
            check_workspace_directory(path, location)
            if index in (1, 3):
                write_bytes(path / MARKER, _ownership(root, path), replace=False)


def _inspect(path, entries, fingerprint):
    info = path.lstat()
    if (path.name.casefold() == ".git" or path.is_symlink() or path.resolve() != path
            or getattr(info, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("Contains a repository or redirected path")
    fingerprint.update(repr((str(path), info.st_ino, info.st_size, info.st_mtime_ns)).encode())
    if S_ISDIR(info.st_mode):
        for child in sorted(path.iterdir()):
            _inspect(child, entries, fingerprint)
    elif not S_ISREG(info.st_mode):
        raise ValueError("Contains a special file")
    entries.append((path, S_ISDIR(info.st_mode), info.st_ino))


def _check_deletable(entries):
    """Probe the entire tree for sharing violations before removing the first file."""
    for target, directory, _ in entries:
        if not directory and target.lstat().st_file_attributes & FILE_ATTRIBUTE_READONLY:
            raise PermissionError(target)
        handle = _winapi.CreateFile(str(target), DELETE_ACCESS, SHARE_READ_WRITE_DELETE, 0,
                                    _winapi.OPEN_EXISTING, OPEN_DIRECTORY_OR_REPARSE_POINT, 0)
        _winapi.CloseHandle(handle)


def folder_review(root, name, generation, *, delete=None, projects=()):
    """Never accept a client-supplied path. Only delete inventoried entries after a matching review."""
    temp = root.parent / "Temp"
    folder = workspace_name(name, generation, None)
    review = []
    for parent in (temp, temp / "Scratch"):
        path = parent / folder
        item: FolderReview = {"path": str(path)}
        removed = 0
        review.append(item)
        try:
            if path.parent != parent or path.resolve() != path or parent.resolve() != parent:
                raise ValueError("Redirected folder")
            if not path.exists():
                item["keep"] = "No folder"
                continue
            if any(project.is_relative_to(path) or path.is_relative_to(project) for project in projects):
                item["keep"] = "Overlaps a linked project"
                continue
            for ancestor in {temp, parent, path}:
                info = ancestor.lstat()
                if not S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
                    raise ValueError("Redirected folder")
            if regular_file_bytes(path / MARKER) != _ownership(root, path):
                item["keep"] = "Existing folder · ownership unverified"
                continue
            entries = []
            fingerprint = sha256()
            _inspect(path, entries, fingerprint)
            item.update(fingerprint=fingerprint.hexdigest(), files=sum(not d for _, d, _ in entries) - 1)
            if delete is None:
                continue
            if item not in delete:
                item["keep"] = "Folder changed after review"
                continue
            _check_deletable(entries)
            # Keep ownership evidence until all user files have been removed.
            entries.sort(key=lambda entry: 2 if entry[0] == path else int(entry[0] == path / MARKER))
            for target, directory, inode in entries:
                current = target.lstat()
                if (not target.is_relative_to(path) or target.resolve() != target or current.st_ino != inode
                        or getattr(current, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT):
                    raise ValueError("Folder changed during cleanup")
                if directory:
                    target.rmdir()
                else:
                    target.unlink()
                removed += 1
            item["deleted"] = True
        except (OSError, ValueError, RecursionError):
            if removed:
                item["keep"] = f"Partial cleanup. Removed {removed} entries. Check the remaining files."
            else:
                item["keep"] = "Folder unavailable or contains locked or protected files"
    return review
