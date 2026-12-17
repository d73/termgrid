"""Plan and synchronize catalog-managed instruction files without starting panes."""

import hashlib
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from stat import FILE_ATTRIBUTE_REPARSE_POINT, S_ISREG

from backend.layout_config import load_layout
from backend.pane_catalog import check_workspace_directory, pane_workspace_paths
from backend.state_io import write_bytes


STAMP = re.compile(rb"<!-- TermGrid instructions: master=(?:[0-9a-f]{7,40}(?:-modified)?|unversioned) "
                   rb"sha256=([0-9a-f]{64}) -->")
NAME_REFERENCE = re.compile(r"(?<!\$)\$\{(?:name|scratch|job_title\.([A-Za-z][A-Za-z0-9_-]*))\}")
BRACED_TEXT = re.compile(r"\$\{|[{}]")
WORKER_TITLES = {f"Worker{number}": f"worker{number}" for number in range(1, 9)}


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


def name_references(text):
    # Pair braces first so a nested token cannot be mistaken for a top-level reference.
    ends = {}
    openings = []
    for marker in BRACED_TEXT.finditer(text):
        if marker[0] == "${":
            start = marker.start()
            ends[start] = None
            openings.append(start)
        elif marker[0] == "{" and openings:
            openings.append(None)
        elif marker[0] == "}" and openings:
            start = openings.pop()
            if start is not None:
                ends[start] = marker.end()

    cursor = 0
    for start, end in ends.items():
        if start < cursor:
            continue
        if end is None:
            # Leave an unclosed fragment alone and resume on the next line.
            newline = text.find("\n", start)
            cursor = len(text) if newline == -1 else newline + 1
            continue
        cursor = end
        match = NAME_REFERENCE.fullmatch(text, start, end)
        if match:
            yield match


def render_names(text, path, name, job_titles, scratch=None):
    parts = []
    cursor = 0
    for match in name_references(text):
        offset = match.start()
        parts.append(text[cursor:offset])
        alias = match[1]
        if alias is None and match[0] == "${scratch}":
            if scratch is None:
                line = text.count("\n", 0, offset) + 1
                column = offset - text.rfind("\n", 0, offset)
                raise ValueError(f"{path}:{line}:{column}: ${{scratch}} is not available in this instruction file")
            parts.append(scratch)
        elif alias is None:
            parts.append(name)
        else:
            matches = job_titles.get(alias, [])
            if len(matches) != 1:
                problem = "ambiguous" if matches else "unknown"
                line = text.count("\n", 0, offset) + 1
                column = offset - text.rfind("\n", 0, offset)
                raise ValueError(f"{path}:{line}:{column}: {problem} job title reference {match[0]}")
            parts.append(matches[0])
        cursor = match.end()
    parts.append(text[cursor:])
    return "".join(parts)


def render(directory, master, text, rules, revision, name, job_titles, scratch=None):
    role = render_names(text, directory / master, name, job_titles, scratch)
    rules = render_names(rules, directory / "rules.md", name, job_titles, scratch)
    body = (role.rstrip("\n") + "\n\n" + rules.lstrip("\n").rstrip("\n") + "\n").encode("utf-8")
    header = f"<!-- TermGrid instructions: master={revision} sha256={digest(body)} -->\n"
    return header.encode("ascii") + body


def generated(content):
    header, _, body = content.partition(b"\n")
    stamp = STAMP.fullmatch(header)
    return stamp is not None and stamp[1].decode("ascii") == digest(body)


@dataclass
class Instruction:
    paths: tuple[Path, Path, Path, Path]
    destination: Path
    desired: bytes
    previous: bytes | None
    backup: Path | None = None


def plan(layout):
    catalog = layout.catalog
    directory = catalog.path.parent
    panes = []
    job_titles = {}
    pane_names = {}
    for pane in layout.panes:
        recipe = catalog.templates[pane["template"]]
        if pane["kind"] == "shell" or pane["role"] == "shell":
            continue
        pane_names[pane["id"].casefold()] = pane["title"]
        title = pane.get("job_title")
        if title is not None:
            job_titles.setdefault(title, []).append(pane["title"])
        if "instructions" not in recipe:
            continue
        mapping = catalog.instruction_fields(pane)
        if not recipe.get("paneWorkspace"):
            raise catalog.location.error(f"{pane['template']} instructions require paneWorkspace")
        master = mapping["master"].value
        if title is None and recipe["instructions"]["master"] == master:
            job_titles.setdefault(Path(master).stem, []).append(pane["title"])
        panes.append((pane, mapping))
    for alias, pane_id in WORKER_TITLES.items():
        job_titles[alias] = [pane_names[pane_id]] if pane_id in pane_names else []

    if not panes:
        return []
    rules = read_master(directory / "rules.md")
    sources = {}
    instructions = []
    workspaces = set()
    for pane, mapping in panes:
        paths = pane_workspace_paths(catalog.root, pane["title"], Path(pane["cwd"]), catalog.location,
                                     pane.get("workspaceGeneration"))
        _, workspace, _, scratch = paths
        if workspace in workspaces:
            raise catalog.location.error(f"Multiple managed panes use instruction workspace {workspace}")
        workspaces.add(workspace)
        for path in paths:
            check_workspace_directory(path, catalog.location)

        master_field = mapping["master"]
        master = master_field.value
        if master not in sources:
            try:
                text = read_master(directory / master)
            except (OSError, ValueError):
                source = layout.instruction_sources[pane["id"]]
                origin = source.error("")
                field_name = ".".join(map(str, source.trail))
                raise master_field.error(
                    f"Instruction master is missing, unreadable or invalid: {master_field.describe(master)}\n"
                    f"selected by pane at {origin.path}:{origin.line}:{origin.column} ({field_name})",
                ) from None
            sources[master] = text, master_revision(directory, (master, "rules.md"))
        text, revision = sources[master]
        desired = render(directory, master, text, rules, revision, pane["title"], job_titles, str(scratch))
        destination = workspace / mapping["destination"].value
        previous = regular_file_bytes(destination)
        item = Instruction(paths, destination, desired, previous)
        if previous is not None and not generated(previous):
            backup_directory = workspace / "instructions-backup"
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
    from backend.team_activation import managed_team

    layout = load_layout(path, root=root, allow_missing_workspaces=True)
    if managed_team(Path(root).resolve(), layout.path) is not None:
        if not check:
            raise ValueError("Managed team instructions can only be published during activation.")
        from backend.team_activation import validate_profile
        from backend.team_profiles import instruction_plan
        from backend.team_store import TeamStore
        items = instruction_plan(TeamStore(root), layout, validate_profile(Path(root).resolve(), layout))
    else:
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
