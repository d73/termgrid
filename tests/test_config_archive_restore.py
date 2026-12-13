"""Rehearse the migration gates using synthetic personal configuration and local Git repos."""

import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import unittest

from backend.layout_config import load_layout
from backend.paths import select_layout
from tests._test_paths import ROOT, TEMP


MANIFEST = json.loads((ROOT / "docs/config-migration-manifest.json").read_text(encoding="utf-8"))
PERSONAL = MANIFEST["personal"]
SHARED = ("config/default.jsonc", "config/default.template.jsonc", "config/example.config.jsonc")


@unittest.skipUnless(shutil.which("git"), "archive rehearsal needs Git")
class ArchiveRestoreTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=TEMP)))
        self.source = self.root / "source"
        self.archive = self.root / "archive"
        self.restore = self.root / "restore"
        for root in (self.source, self.archive, self.restore):
            root.mkdir()
            self.git(root, "init", "--quiet")
            self.git(root, "config", "core.autocrlf", "true")
        shutil.copyfile(ROOT / ".gitignore", self.source / ".gitignore")
        ignore = "\n".join(MANIFEST["archiveIgnore"]) + "\n"
        (self.archive / ".gitignore").write_bytes(ignore.encode())
        self.git(self.archive, "add", "--", ".gitignore")
        self.git(self.archive, "commit", "-m", "Ignore private files")
        self.assertEqual(self.git(self.archive, "ls-tree", "-r", "--name-only", "HEAD"), b".gitignore\n")
        self.archive_baseline = self.git(self.archive, "rev-parse", "HEAD")
        for path in SHARED:
            self.write(self.restore, path, (ROOT / path).read_bytes())
        self.git(self.restore, "add", "--", *SHARED)
        self.git(self.restore, "commit", "-m", "Shipped shared catalog")
        for row in PERSONAL:
            self.write(self.source, row["source"], b"original\n")
            self.git(self.source, "add", "-f", "--", row["source"])  # Simulate the legacy tracked index.
        self.git(self.source, "commit", "-m", "Legacy tracked paths")

    @staticmethod
    def git(root, *args, check=True):
        result = subprocess.run(
            ["git", "-c", "user.name=TermGrid Test",
             "-c", "user.email=termgrid-test@example.invalid", "-c", "commit.gpgsign=false",
             "-C", str(root), *args],
            check=check, capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        return result.stdout if check else result.returncode

    @staticmethod
    def write(root, relative, data):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def synthetic_outputs(self):
        layout = ('// Keep this comment.\r\n{"profile": "%s", "template_file": "%s", '
                  '"workspaces": [{"workspace": "Empty", "panes": []}]}\r\n')
        catalog = b'{"pane_templates": {}}\n'
        return {
            "config/layouts/dchatroom.jsonc": (layout % ("pilot-chat", "../dChatroom/config.jsonc")).encode(),
            "config/layouts/derek.jsonc": (layout % ("pilot-agent", "../agentchattr.config.jsonc")).encode(),
            "config/dChatroom/config.jsonc": catalog,
            "config/agentchattr.config.jsonc": catalog,
            "config/launchers/start-ai-dchatroom.bat": b"@rem synthetic launcher, never executed\r\n",
        }

    def archive_commit(self, outputs):
        self.assertEqual(self.git(self.archive, "rev-parse", "HEAD"), self.archive_baseline)
        self.assertEqual(self.git(self.archive, "diff", "--cached", "--name-only"), b"")
        self.assertEqual(set(outputs), {row["live"] for row in PERSONAL})
        for row in PERSONAL:
            # This fixture has no credential values or external inputs. Real payloads need manual review.
            relative = row["archive"]
            self.assertEqual(self.git(self.archive, "check-ignore", "--no-index", "--", relative, check=False), 1)
            self.write(self.archive, relative, outputs[row["live"]])
            oid = self.git(self.archive, "hash-object", "-w", "--no-filters", "--", relative).decode().strip()
            self.git(self.archive, "update-index", "--add", "--cacheinfo", f"100644,{oid},{relative}")
        staged = self.git(self.archive, "diff", "--cached", "--name-only", "-z")
        self.assertEqual(set(staged.decode().strip("\0").split("\0")), {row["archive"] for row in PERSONAL})
        self.git(self.archive, "commit", "-m", "Archive reviewed synthetic personal configuration")
        return self.git(self.archive, "rev-parse", "HEAD").decode().strip()

    def verified_blobs(self, commit, approved):
        paths = self.git(self.archive, "diff-tree", "--no-commit-id", "--name-only", "-r", "-z", commit)
        self.assertEqual(set(paths.decode().strip("\0").split("\0")), {row["archive"] for row in PERSONAL})
        blobs = {row["live"]: self.git(self.archive, "cat-file", "blob", f'{commit}:{row["archive"]}')
                 for row in PERSONAL}
        self.assertEqual(blobs, approved)
        return blobs

    def restore_verified_blobs(self, blobs):
        self.install_verified_blobs(self.restore, blobs)

    def install_verified_blobs(self, root, blobs):
        for path, data in blobs.items():
            destination = root
            for part in Path(path).parts:
                destination /= part
                try:
                    metadata = destination.lstat()
                except FileNotFoundError:
                    continue
                if stat.S_ISLNK(metadata.st_mode) or (
                    getattr(metadata, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                ):
                    raise ValueError(f"Redirected restore path: {path}")
            if destination.exists() and destination.read_bytes() != data:
                raise FileExistsError(path)
        for path, data in blobs.items():
            destination = root / path
            if not destination.exists():
                staging = destination.with_name(destination.name + ".rehearsal-tmp")
                self.write(root, staging.relative_to(root), data)
                os.replace(staging, destination)

    def move_original_to_rollback(self, relative, expected, installed=None):
        source = self.source / relative
        rollback = self.root / "rollback" / relative
        if rollback.exists():
            if rollback.read_bytes() != expected or (source.exists() and source.read_bytes() != installed):
                raise FileExistsError(relative)
            return
        if source.read_bytes() != expected:
            raise FileExistsError(relative)
        rollback.parent.mkdir(parents=True, exist_ok=True)
        source.rename(rollback)

    def test_ignore_ownership_and_ordered_archive_restore_before_untracking(self):
        for path in SHARED:
            self.write(self.source, path, (ROOT / path).read_bytes())
        self.git(self.source, "add", "-f", "--", *SHARED)
        self.git(self.source, "commit", "-m", "Shipped configuration already tracked")
        for row in PERSONAL:
            for path in (row["source"], row["live"]):
                self.assertEqual(self.git(self.source, "check-ignore", "--no-index", "--", path, check=False), 0)
            self.assertEqual(self.git(
                self.archive, "check-ignore", "--no-index", "--", row["archive"], check=False,
            ), 1)
        for root, prefix in ((self.source, ""), (self.archive, "termgrid/")):
            for path in ("config/secrets/test.txt", "test.env", ".env.test"):
                self.assertEqual(self.git(root, "check-ignore", "--no-index", "--", prefix + path, check=False), 0)
            self.write(root, prefix + "config/secrets/test.txt", b"FAKE_CREDENTIAL=synthetic-fixture\n")
            self.assertNotEqual(self.git(root, "add", "--", prefix + "config/secrets/test.txt", check=False), 0)
        for path in SHARED:
            self.assertEqual(self.git(self.source, "check-ignore", "--", path, check=False), 1, path)

        approved = self.synthetic_outputs()
        commit = self.archive_commit(approved)
        blobs = self.verified_blobs(commit, approved)
        self.restore_verified_blobs(blobs)
        self.restore_verified_blobs(blobs)  # A repeat restore needs no additional archive commit.
        self.assertEqual(self.git(self.archive, "rev-list", "--count", "HEAD"), b"2\n")
        for name, profile in (("dchatroom", "pilot-chat"), ("derek", "pilot-agent")):
            path = self.restore / f"config/layouts/{name}.jsonc"
            self.assertEqual(load_layout(path, root=self.restore).profile, profile)
            self.assertEqual(path.read_bytes(), approved[path.relative_to(self.restore).as_posix()])
        for row in PERSONAL:
            self.git(self.source, "rm", "--cached", "--", row["source"])
            self.assertEqual((self.source / row["source"]).read_bytes(), b"original\n")
        removed = self.git(self.source, "diff", "--cached", "--diff-filter=D", "--name-only").decode().splitlines()
        self.assertEqual(set(removed), {row["source"] for row in PERSONAL})
        tracked_shared = self.git(self.source, "ls-files", "--", *SHARED).decode().splitlines()
        self.assertEqual(set(tracked_shared), set(SHARED))
        for relative, data in blobs.items():
            self.assertEqual((self.restore / relative).read_bytes(), data)

        # Bring the verified files into the same disposable source tree only after the restore gate.
        self.write(self.source, "config/default.jsonc", (ROOT / "config/default.jsonc").read_bytes())
        for row in PERSONAL:
            self.move_original_to_rollback(row["source"], b"original\n")
        for row in PERSONAL:
            self.move_original_to_rollback(row["source"], b"original\n")
        self.install_verified_blobs(self.source, blobs)
        self.install_verified_blobs(self.source, blobs)
        for row in PERSONAL:
            installed = blobs[row["live"]] if row["source"] == row["live"] else None
            self.move_original_to_rollback(row["source"], b"original\n", installed)
        for name, profile in (("dchatroom", "pilot-chat"), ("derek", "pilot-agent")):
            final = self.source / f"config/layouts/{name}.jsonc"
            for selected in (self.source / f"{name}.jsonc", final):
                self.assertEqual(select_layout(self.source, selected, migrate=False), final)
                self.assertEqual(load_layout(final, root=self.source).profile, profile)
        self.assertFalse((self.source / "dchatroom.jsonc").exists())
        self.assertEqual((self.root / "rollback/dchatroom.jsonc").read_bytes(), b"original\n")

    def test_interrupted_rollback_retry_preserves_operator_edit(self):
        first, second = (row["source"] for row in PERSONAL[:2])
        self.move_original_to_rollback(first, b"original\n")
        self.write(self.source, second, b"operator edit")
        self.move_original_to_rollback(first, b"original\n")
        with self.assertRaises(FileExistsError):
            self.move_original_to_rollback(second, b"original\n")
        self.assertEqual((self.source / second).read_bytes(), b"operator edit")
        self.assertEqual((self.root / "rollback" / first).read_bytes(), b"original\n")
        self.assertEqual(self.git(self.source, "diff", "--cached", "--name-only"), b"")

    def test_failed_commit_verification_and_conflict_keep_legacy_index(self):
        approved = self.synthetic_outputs()
        target = PERSONAL[0]["live"]
        changed = approved | {target: b"changed"}
        commit = self.archive_commit(changed)
        with self.assertRaises(AssertionError):
            self.verified_blobs(commit, approved)
        blobs = self.verified_blobs(commit, changed)
        self.write(self.restore, target, b"operator edit")
        with self.assertRaises(FileExistsError):
            self.restore_verified_blobs(blobs)
        self.assertEqual((self.restore / target).read_bytes(), b"operator edit")
        self.assertFalse((self.restore / PERSONAL[-1]["live"]).exists())
        self.assertEqual(self.git(self.source, "diff", "--cached", "--name-only"), b"")
        self.assertEqual(
            set(self.git(self.source, "ls-files").decode().splitlines()), {row["source"] for row in PERSONAL},
        )

    def test_refuses_redirected_restore_parent_without_touching_target(self):
        approved = self.synthetic_outputs()
        blobs = self.verified_blobs(self.archive_commit(approved), approved)
        outside = self.root / "outside"
        outside.mkdir()
        redirected = self.restore / "config/layouts"
        try:
            redirected.symlink_to(outside, target_is_directory=True)
        except (NotImplementedError, OSError) as exc:
            if os.name != "nt":
                self.skipTest(f"Directory symlinks unavailable ({type(exc).__name__})")
            result = subprocess.run(
                ["cmd.exe", "/d", "/c", "mklink", "/J", str(redirected), str(outside)],
                capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
            )
            if result.returncode != 0:
                self.skipTest("Directory symlinks and junctions unavailable")
            self.addCleanup(redirected.rmdir)

        with self.assertRaisesRegex(ValueError, "Redirected restore path"):
            self.restore_verified_blobs(blobs)
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual(self.git(self.source, "diff", "--cached", "--name-only"), b"")
