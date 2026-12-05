import hashlib
import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend import launch_entry, pane_instructions
from tests._test_paths import ROOT, TEMP


class PaneInstructionTests(unittest.TestCase):
    def setUp(self):
        self.parent = Path(self.enterContext(TemporaryDirectory(dir=TEMP))).resolve()
        self.root = self.parent / "TermGrid"
        self.config = self.root / "config"
        self.config.mkdir(parents=True)
        (self.config / "default.jsonc").write_bytes((ROOT / "config/default.jsonc").read_bytes())
        self.layout = self.root / "layout.jsonc"
        self.temp = self.parent / "Temp"
        self.masters = self.config / "profile"
        self.masters.mkdir()
        self.catalog = self.masters / "config.jsonc"
        self.recipe = {
            "executable": sys.executable, "paneWorkspace": True, "cwd": "${APP}/../Temp/${name}",
        }
        self.recipes = {
            "codex": self.recipe | {"instructions": {"master": "worker.md", "destination": "AGENTS.md"}},
            "anthropic": self.recipe | {"instructions": {"master": "Claude.md", "destination": "CLAUDE.md"}},
            "google": self.recipe | {"instructions": {"master": "GEMINI.md", "destination": "GEMINI.md"}},
            "terminal": {"executable": sys.executable, "role": "shell", "cwd": "${APP}"},
        }
        self.write_catalog()
        self.write_layout([
            {"template": "codex", "names": ["First", "Second"]},
            {"template": "anthropic", "name": "Reviewer"},
            {"template": "google", "name": "Designer"},
            {"template": "terminal", "name": "Console"},
        ])
        for name, content in {
            "worker.md": b"Worker role\r\n", "Claude.md": b"Reviewer role\n",
            "GEMINI.md": b"Designer role\n", "rules.md": b"\xef\xbb\xbfShared rules\r\n",
        }.items():
            (self.masters / name).write_bytes(content)
        self.enterContext(patch.object(launch_entry, "app_root", return_value=self.root))
        self.enterContext(patch.object(pane_instructions, "master_revision", return_value="bf9802c"))
        self.enterContext(patch.dict("sys.modules", {"backend.launcher": None}))

    def write_catalog(self):
        self.catalog.write_text(json.dumps({"pane_templates": self.recipes}), encoding="utf-8")

    def write_layout(self, panes):
        self.layout.write_text(json.dumps({
            "template_file": "config/profile/config.jsonc",
            "workspaces": [{"workspace": "Test", "panes": panes}],
        }), encoding="utf-8")

    def command(self, mode="sync"):
        output, errors = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            result = launch_entry.main(["--config", str(self.layout), f"--{mode}-instructions"])
        return result, output.getvalue() + errors.getvalue()

    def test_expanded_master_paths_are_scoped_and_sync_is_planned_before_writes(self):
        defaults = "config/default.template.jsonc"
        (self.root / defaults).write_bytes((ROOT / defaults).read_bytes())
        self.recipes["codex"]["instructions"]["master"] = "${name}.md"
        self.write_catalog()
        self.write_layout([{"template": "codex", "names": ["${TG_FIRST}", "Raver"]}])
        self.enterContext(patch.dict(os.environ, {"TG_FIRST": "Techno"}))
        (self.masters / "Techno.md").write_text("Techno role", encoding="utf-8")
        protected = self.temp / "Techno" / "AGENTS.md"
        protected.parent.mkdir(parents=True)
        protected.write_bytes(b"Hand authored")
        for mode in ("check", "sync"):
            code, output = self.command(mode)
            self.assertEqual(1, code)
            self.assertIn("instructions.master", output)
            self.assertIn("Raver.md", output)
            self.assertEqual([protected], list(protected.parent.iterdir()))
            self.assertEqual(b"Hand authored", protected.read_bytes())
            self.assertFalse((self.temp / "Raver").exists())
        protected.unlink()
        (self.masters / "Raver.md").write_text("Raver role", encoding="utf-8")
        self.assertEqual(3, self.command("check")[0])
        self.assertEqual(0, self.command()[0])
        paths = [self.temp / name / "AGENTS.md" for name in ["Techno", "Raver"]]
        self.assertIn(b"Techno role\n\nShared rules\n", paths[0].read_bytes())
        self.assertIn(b"Raver role\n\nShared rules\n", paths[1].read_bytes())
        before = [(path.read_bytes(), path.stat().st_mtime_ns) for path in paths]
        self.assertEqual(0, self.command()[0])
        self.assertEqual(before, [(path.read_bytes(), path.stat().st_mtime_ns) for path in paths])

    def test_checks_without_writes_and_generates_all_provider_files(self):
        self.assertEqual(3, self.command("check")[0])
        self.assertFalse(self.temp.exists())
        self.assertEqual(0, self.command()[0])
        for pane, filename, role in (
            ("First", "AGENTS.md", "Worker"), ("Second", "AGENTS.md", "Worker"),
            ("Reviewer", "CLAUDE.md", "Reviewer"), ("Designer", "GEMINI.md", "Designer"),
        ):
            with self.subTest(pane=pane):
                path = self.temp / pane / filename
                header, body = path.read_bytes().split(b"\n", 1)
                signature = hashlib.sha256(body).hexdigest()
                self.assertEqual(f"<!-- TermGrid instructions: master=bf9802c sha256={signature} -->".encode(), header)
                self.assertEqual(f"{role} role\n\nShared rules\n".encode(), body)
                self.assertTrue((path.parent / "temp").is_dir())
        self.assertFalse((self.temp / "Console").exists())
        with patch.object(pane_instructions, "write_bytes") as writer:
            self.assertEqual(0, self.command()[0])
        writer.assert_not_called()
        self.assertEqual(0, self.command("check")[0])

    def test_new_pane_and_rule_change_leave_scratch_untouched(self):
        self.assertEqual(0, self.command()[0])
        scratch = self.temp / "First" / "temp" / "working.txt"
        scratch.write_text("keep", encoding="utf-8")
        self.write_layout([{"template": "codex", "names": ["First", "New"]}])
        (self.masters / "rules.md").write_text("Updated rules", encoding="utf-8")
        self.assertEqual(3, self.command("check")[0])
        self.assertFalse((self.temp / "New").exists())
        self.assertEqual(0, self.command()[0])
        first, new = [self.temp / name / "AGENTS.md" for name in ("First", "New")]
        self.assertEqual(first.read_bytes(), new.read_bytes())
        self.assertIn(b"Updated rules\n", new.read_bytes())
        self.assertEqual("keep", scratch.read_text(encoding="utf-8"))

    def test_protects_hand_authored_and_edited_generated_files(self):
        workspace = self.temp / "First"
        workspace.mkdir(parents=True)
        hand_authored = workspace / "AGENTS.md"
        original = b"Hand authored\r\n"
        hand_authored.write_bytes(original)
        self.assertEqual(3, self.command("check")[0])
        self.assertFalse((workspace / "temp").exists())
        status, output = self.command()
        self.assertEqual(1, status)
        self.assertIn(str(hand_authored), output)
        backup_dir = workspace / "temp" / "instructions-backup"
        backup, = backup_dir.iterdir()
        self.assertIn(str(backup), output)
        self.assertEqual(original, backup.read_bytes())
        self.assertEqual(original, hand_authored.read_bytes())
        self.assertFalse((self.temp / "Second").exists())

        self.assertEqual(1, self.command()[0])
        self.assertEqual([backup], list(backup_dir.iterdir()))
        hand_authored.unlink()
        self.assertEqual(0, self.command()[0])
        edited = hand_authored.read_bytes() + b"Additional hand edits\n"
        hand_authored.write_bytes(edited)
        self.assertEqual(1, self.command()[0])
        self.assertEqual(edited, hand_authored.read_bytes())
        self.assertIn(edited, [path.read_bytes() for path in backup_dir.iterdir()])

    def test_validates_later_mapping_and_master_before_writing(self):
        (self.masters / "GEMINI.md").unlink()
        result, response = self.command()
        self.assertEqual(1, result)
        self.assertIn("Instruction master is missing", " ".join(response.split()))
        self.assertFalse(self.temp.exists())
        self.recipes["google"]["instructions"]["master"] = "../outside.md"
        self.write_catalog()
        self.assertEqual(1, self.command()[0])
        self.assertFalse(self.temp.exists())

    @unittest.skipUnless(os.name == "nt", "Windows junction")
    def test_rejects_destination_junction_before_writing_other_panes(self):
        workspace = self.temp / "Second"
        workspace.mkdir(parents=True)
        outside = self.parent / "outside"
        outside.mkdir()
        original = outside / "original.md"
        original.write_bytes(b"Outside the pane workspace")
        destination = workspace / "AGENTS.md"
        completed = subprocess.run(
            ["cmd.exe", "/d", "/c", "mklink", "/J", str(destination), str(outside)],
            capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if completed.returncode:
            self.skipTest("junction creation failed in this environment")
        try:
            for mode in ("check", "sync"):
                with self.subTest(mode=mode):
                    status, response = self.command(mode)
                    self.assertEqual(1, status)
                    self.assertIn("Expected a regular instruction file", " ".join(response.split()))
                    self.assertFalse((self.temp / "First").exists())
                    self.assertFalse((workspace / "temp").exists())
                    self.assertTrue(destination.is_junction())
                    self.assertEqual([original], list(outside.iterdir()))
                    self.assertEqual(b"Outside the pane workspace", original.read_bytes())
        finally:
            destination.rmdir()

    @unittest.skipUnless(os.name == "nt", "Windows junction")
    def test_rejects_backup_junction_before_creating_more_workspaces(self):
        workspace = self.temp / "First"
        scratch = workspace / "temp"
        scratch.mkdir(parents=True)
        (workspace / "AGENTS.md").write_bytes(b"Protected")
        outside = self.parent / "outside"
        outside.mkdir()
        junction = scratch / "instructions-backup"
        completed = subprocess.run(
            ["cmd.exe", "/d", "/c", "mklink", "/J", str(junction), str(outside)],
            capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if completed.returncode:
            self.skipTest("junction creation failed in this environment")
        try:
            status, response = self.command()
            self.assertEqual(1, status)
            self.assertIn("junction", response)
            self.assertEqual([], list(outside.iterdir()))
            self.assertFalse((self.temp / "Second").exists())
        finally:
            junction.rmdir()

    def test_destination_created_during_sync_is_preserved(self):
        self.write_layout([{"template": "codex", "name": "First"}])
        atomic_write = pane_instructions.write_bytes

        def create_before_install(path, content, *, before_replace, replace):
            def concurrent_write():
                before_replace()
                path.write_bytes(b"manual")

            atomic_write(path, content, before_replace=concurrent_write, replace=replace)

        with patch.object(pane_instructions, "write_bytes", side_effect=create_before_install):
            self.assertEqual(1, self.command()[0])
        workspace = self.temp / "First"
        self.assertEqual(b"manual", (workspace / "AGENTS.md").read_bytes())
        self.assertEqual({"AGENTS.md", "temp"}, {path.name for path in workspace.iterdir()})

    def test_explicit_config_required(self):
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
            launch_entry.main(["--sync-instructions"])
        self.assertEqual(2, error.exception.code)
