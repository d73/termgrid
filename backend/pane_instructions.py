"""Plan and synchronize catalog-managed instruction files without starting panes."""

import hashlib
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from stat import FILE_ATTRIBUTE_REPARSE_POINT, S_ISREG

from backend.layout_config import check_workspace_directory, load_layout, pane_workspace_paths
from backend.state_io import write_bytes


STAMP = re.compile(rb"<!-- TermGrid instructions: master=(?:[0-9a-f]{7,40}(?:-modified)?|unversioned) "
                   rb"sha256=([0-9a-f]{64}) -->")


def digest(content):
    return hashlib.sha256(content).hexdigest()


def regular_file_bytes(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (not S_ISREG(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT
            or path.resolve() != path):
        raise ValueError(f"Expected a regular instruction file without a filesystem alias: {path}")
    return path.read_bytes()


def read_master(path):
    content = regular_file_bytes(path)
    if content is None:
        raise ValueError(f"Instruction master is missing: {path}")
    try:
        text = content.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError as exc:
        raise ValueError(f"Instruction master must use UTF-8: {path}") from exc
    if not text.strip():
        raise ValueError(f"Instruction master is empty: {path}")
    return text


def master_revision(directory, names):
    def git(*args):
        result = subprocess.run(
            ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(directory),
             *args, "--", *names],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace",
            check=True, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        return result.stdout.strip()

    try:
        revision = git("log", "-1", "--format=%h")
        if re.fullmatch(r"[0-9a-f]{7,40}", revision):
            return revision + ("-modified" if git("status", "--porcelain", "--untracked-files=normal") else "")
    except (OSError, subprocess.SubprocessError):
        pass
    return "unversioned"


def render(directory, master, rules):
    role = read_master(directory / master)
    body = (role.rstrip("\n") + "\n\n" + rules.lstrip("\n").rstrip("\n") + "\n").encode("utf-8")
    revision = master_revision(directory, (master, "rules.md"))
    header = f"<!-- TermGrid instructions: master={revision} sha256={digest(body)} -->\n"
    return header.encode("ascii") + body


def generated(content):
    header, _, body = content.partition(b"\n")
    stamp = STAMP.fullmatch(header)
    return stamp is not None and stamp[1].decode("ascii") == digest(body)


@dataclass
class Instruction:
    paths: tuple[Path, Path, Path]
    destination: Path
    desired: bytes
    previous: bytes | None
    backup: Path | None = None


def plan(layout):
    catalog = layout.catalog
    directory = catalog.path.parent
    rules = None
    rendered = {}
    instructions = []
    workspaces = set()
    for pane in layout.panes:
        recipe = catalog.templates[pane["template"]]
        if "instructions" not in recipe or pane["kind"] == "shell" or pane["role"] == "shell":
            continue
        mapping = catalog.instruction_fields(pane)
        if not recipe.get("paneWorkspace"):
            raise catalog.location.error(f"{pane['template']} instructions require paneWorkspace")
        paths = pane_workspace_paths(catalog.root, pane["title"], Path(pane["cwd"]), catalog.location)
        _, workspace, scratch = paths
        if workspace in workspaces:
            raise catalog.location.error(f"Multiple managed panes use instruction workspace {workspace}")
        workspaces.add(workspace)
        for path in paths:
            check_workspace_directory(path, catalog.location)

        master_field = mapping["master"]
        master = master_field.value
        if rules is None:
            rules = read_master(directory / "rules.md")
        if master not in rendered:
            try:
                rendered[master] = render(directory, master, rules)
            except (OSError, ValueError):
                raise master_field.error(
                    f"Instruction master is missing, unreadable or invalid: {master_field.describe(master)}",
                ) from None
        desired = rendered[master]
        destination = workspace / mapping["destination"].value
        previous = regular_file_bytes(destination)
        item = Instruction(paths, destination, desired, previous)
        if previous is not None and not generated(previous):
            backup_directory = scratch / "instructions-backup"
            check_workspace_directory(backup_directory, catalog.location)
            item.backup = backup_directory / f"{destination.name}.{digest(previous)}.bak"
            saved = regular_file_bytes(item.backup)
            if saved is not None and saved != previous:
                raise ValueError(f"Existing instruction backup has unexpected contents: {item.backup}")
        instructions.append(item)
    return instructions


def save_backup(item, location):
    for path in (*item.paths, item.backup.parent):
        check_workspace_directory(path, location, create=True)
    if regular_file_bytes(item.destination) != item.previous:
        raise ValueError(f"Instruction file changed during sync: {item.destination}")
    try:
        write_bytes(item.backup, item.previous, replace=False)
    except FileExistsError:
        if regular_file_bytes(item.backup) != item.previous:
            raise
    print(f"Protected instruction left in place: {item.destination}\nBackup: {item.backup}")


def update(item, location):
    for path in item.paths:
        check_workspace_directory(path, location, create=True)
    if item.previous == item.desired:
        return

    def verify_destination():
        for path in item.paths:
            if not check_workspace_directory(path, location):
                raise ValueError(f"Pane workspace disappeared during sync: {path}")
        if regular_file_bytes(item.destination) != item.previous:
            raise ValueError(f"Instruction file changed during sync: {item.destination}")

    write_bytes(item.destination, item.desired, before_replace=verify_destination, replace=item.previous is not None)


def sync_instructions(path, root, *, check=False):
    layout = load_layout(path, root=root, allow_missing_workspaces=True)
    items = plan(layout)
    if check:
        drift = False
        for item in items:
            if item.backup:
                print(f"Protected instruction differs: {item.destination}\nBackup on sync: {item.backup}")
            elif item.previous != item.desired:
                state = "Missing" if item.previous is None else "Outdated"
                print(f"{state} instruction: {item.destination}")
            elif not item.paths[-1].is_dir():
                print(f"Missing scratch directory: {item.paths[-1]}")
            else:
                continue
            drift = True
        return 3 if drift else 0

    protected = [item for item in items if item.backup]
    if protected:
        for item in protected:
            save_backup(item, layout.catalog.location)
        return 1

    for item in items:
        update(item, layout.catalog.location)
    return 0
