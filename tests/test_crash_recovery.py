"""Exercise real filesystem commits across abrupt interpreter exits."""
import errno
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.state_io import write_bytes
from backend.team_operations import create_team
from backend.team_profiles import profile_files, verify_files
from backend.team_retirement import retire_agent
from backend.team_store import TeamConflict, TeamRepository, TeamStore
from tests._test_paths import ROOT, TEMP


def create(store):
    directory = {"version": 1, "agents": {"Ada": {"ai": "codex"}},
                 "teams": {"Alpha": {"members": {"Ada": {"jobTitle": "Lead"}}}}}
    create_team(store, directory, "Alpha", "new")


def interrupt(root, operation, when):
    store = TeamStore(root)
    replace = TeamRepository.replace

    def crash(repository, document, revision):
        if when == "after":
            replace(repository, document, revision)
        os._exit(73)

    with patch.object(TeamRepository, "replace", crash):
        if operation == "create":
            create(store)
        else:
            revision = store.snapshot()["revision"]
            review = retire_agent(store, "Ada", revision)
            retire_agent(store, "Ada", revision, confirm=review, typed_name="Ada")


class RecoveryTests(unittest.TestCase):
    def store(self):
        root = Path(self.enterContext(TemporaryDirectory(dir=TEMP))) / "TermGrid"
        config = root / "config"
        config.mkdir(parents=True)
        shutil.copyfile(ROOT / "config/default.template.jsonc", config / "default.template.jsonc")
        return TeamStore(root)

    def test_killed_writer_before_and_after_commit(self):
        for operation in ("create", "retire"):
            for when in ("before", "after"):
                with self.subTest(operation=operation, when=when):
                    store = self.store()
                    if operation == "retire":
                        create(store)
                    child = subprocess.run([sys.executable, "-m", "tests.test_crash_recovery",
                                            store.root, operation, when], cwd=ROOT, timeout=20)
                    self.assertEqual(child.returncode, 73)
                    snapshot = store.snapshot()
                    self.assertFalse(store.journal.exists())
                    self.assertEqual(snapshot, store.snapshot())
                    if operation == "create" and when == "before":
                        self.assertEqual(snapshot["revision"], "new")
                        create(store)
                    directory = store.snapshot()["directory"]
                    folder = store.profile_folder("Alpha")
                    if operation == "retire" and when == "after":
                        self.assertFalse(directory["teams"])
                        self.assertFalse(folder.exists())
                    else:
                        verify_files(store.root, folder, profile_files(directory, "Alpha"))

    def test_invalid_journal_is_preserved(self):
        store = self.store()
        create(store)
        for raw in (b"{", b"null", b'{"changes":{}}', b"\xff"):
            store.journal.write_bytes(raw)
            with self.assertRaisesRegex(TeamConflict, "journal"):
                store.snapshot()
            self.assertEqual(store.journal.read_bytes(), raw)

    def test_failed_atomic_writes_preserve_existing_bytes_and_remove_staging_file(self):
        path = self.store().path
        path.write_bytes(b"original")
        for method, error in (("fsync", OSError(errno.ENOSPC, "full")), ("replace", PermissionError())):
            with patch("backend.state_io.os." + method, side_effect=error), self.assertRaises(OSError):
                write_bytes(path, b"new")
            self.assertEqual(path.read_bytes(), b"original")
            self.assertEqual(set(path.parent.iterdir()), {path, path.parent / "default.template.jsonc"})


if __name__ == "__main__":
    interrupt(*sys.argv[1:])
