import hashlib
import json
import os
import shutil
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend import launch_entry, pane_instructions
from backend.layout_config import LayoutConfigError, load_layout
from tests._test_paths import ROOT, TEMP


class PaneInstructionTests(unittest.TestCase):
    def setUp(self):
        self.parent = Path(self.enterContext(TemporaryDirectory(dir=TEMP))).resolve()
        self.root = self.parent / "TermGrid"
        self.config = self.root / "config"
        self.config.mkdir(parents=True)
        for default in ("default.jsonc", "default.template.jsonc"):
            (self.config / default).write_bytes((ROOT / "config" / default).read_bytes())
        self.layout = self.root / "layout.jsonc"
        self.temp = self.parent / "Temp"
        self.scratch = self.temp / "Scratch"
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

    def test_shared_recipe_uses_explicit_titles_with_catalog_fallback(self):
        self.recipes["codex"]["instructions"]["master"] = "${job_title}.md"
        self.catalog.write_text(json.dumps({
            "variables": {"job_title": "worker"}, "pane_templates": self.recipes,
        }), encoding="utf-8")
        (self.masters / "Tech.md").write_text("Tech role for ${name}", encoding="utf-8")
        (self.masters / "Reviewer.md").write_text("Ask ${job_title.Tech}. Keep $${job_title.Tech}.", encoding="utf-8")
        panes = [
            {"template": "codex", "name": "First", "job_title": "Tech"},
            {"template": "codex", "name": "Second", "job_title": "Reviewer", "id": "ReviewerPane"},
            {"template": "codex", "name": "Worker A", "id": "Worker1"},
        ]
        self.write_layout(panes)
        self.assertEqual(3, self.command("check")[0])
        self.assertEqual(0, self.command()[0])
        paths = [self.temp / pane["name"] / "AGENTS.md" for pane in panes]
        self.assertIn(b"Tech role for First", paths[0].read_bytes())
        self.assertIn(b"Ask First. Keep $${job_title.Tech}.", paths[1].read_bytes())
        self.assertIn(b"Worker role", paths[2].read_bytes())
        snapshots = [(path.read_bytes(), path.stat().st_mtime_ns) for path in paths]
        self.assertEqual(0, self.command()[0])
        self.assertEqual(snapshots, [(path.read_bytes(), path.stat().st_mtime_ns) for path in paths])

        panes[0]["name"] = "Renamed"
        self.write_layout(panes)
        self.assertEqual(0, self.command()[0])
        self.assertIn(b"Ask Renamed.", paths[1].read_bytes())
        before = paths[1].read_bytes()
        for case, changes, expected in [
            ("missing", {"job_title": "Missing"}, "Missing.md"),
            ("case", {}, "unknown job title"),
            ("duplicate", {}, "ambiguous job title"),
        ]:
            with self.subTest(case=case):
                (self.masters / "Reviewer.md").write_text(
                    "Ask ${job_title.tech}." if case == "case" else "Ask ${job_title.Tech}.", encoding="utf-8",
                )
                profile = [panes[0] | {"name": "Unused"} | changes, *panes[1:]]
                if case == "duplicate":
                    profile.append({"template": "codex", "name": "Duplicate", "job_title": "Tech"})
                self.write_layout(profile)
                for mode in ("check", "sync"):
                    code, output = self.command(mode)
                    self.assertEqual(1, code, output)
                    self.assertIn(expected, " ".join(output.split()), output)
                    if case == "missing":
                        self.assertIn("instructions.master", output)
                        self.assertIn("panes.0.job_title", output)
                    self.assertEqual(before, paths[1].read_bytes())
                    self.assertFalse((self.temp / "Unused").exists())

    def test_recipe_without_a_title_binding_names_the_pane_and_mapping(self):
        self.recipes["codex"]["instructions"]["master"] = "${job_title}.md"
        self.write_catalog()
        self.write_layout([{"template": "codex", "name": "Untitled"}])
        with self.assertRaises(LayoutConfigError) as raised:
            load_layout(self.layout, root=self.root, allow_missing_workspaces=True)
        self.assertEqual(self.layout, raised.exception.path)
        self.assertIn(str(self.catalog), raised.exception.message)
        for mode in ("check", "sync"):
            code, output = self.command(mode)
            self.assertEqual(1, code)
            self.assertIn("no binding for ${job_title} in this pane ('Untitled')", " ".join(output.split()))
            self.assertFalse(self.temp.exists())

    def test_renders_job_titles_and_self_per_pane_after_rename(self):
        self.recipes["anthropic"]["instructions"]["master"] = "Tech.md"
        self.write_catalog()
        sources = {
            "Tech.md": b"# ${name}\nPair with ${job_title.Worker2}.\n",
            "worker.md": b"# ${name}\r\nAsk ${job_title.Tech}.\r\n",
            "rules.md": (
                b"Notify ${job_title.Worker1}. Keep ${APP}, ${role.Tech}, $ ${HOME} and $${name}.\n"
                b"Keep malformed ${job_title.}, ${job_title.Tech!} and ${job_title.Unclosed\n"
            ),
        }
        for name, content in sources.items():
            (self.masters / name).write_bytes(content)

        def select_tech(tech):
            self.write_layout([
                {"template": "codex", "id": "worker1", "name": "First $${job_title.Tech}"},
                {"template": "codex", "id": "Worker2", "name": "Second"},
                {"template": "anthropic", "name": tech},
            ])

        def check_bodies(tech):
            paths = [
                self.temp / "First ${job_title.Tech}" / "AGENTS.md",
                self.temp / "Second" / "AGENTS.md",
                self.temp / tech / "CLAUDE.md",
            ]
            shared = (
                "Notify First ${job_title.Tech}. Keep ${APP}, ${role.Tech}, $ ${HOME} and $${name}.\n"
                "Keep malformed ${job_title.}, ${job_title.Tech!} and ${job_title.Unclosed\n"
            )
            expected = [
                f"# First ${{job_title.Tech}}\nAsk {tech}.\n\n{shared}",
                f"# Second\nAsk {tech}.\n\n{shared}",
                f"# {tech}\nPair with Second.\n\n{shared}",
            ]
            for path, body in zip(paths, expected, strict=True):
                header, _, actual = path.read_bytes().partition(b"\n")
                self.assertEqual(body.encode(), actual)
                self.assertTrue(pane_instructions.generated(header + b"\n" + actual))
            return paths

        select_tech("Hercules")
        self.assertEqual((0, ""), self.command())
        check_bodies("Hercules")
        select_tech("Atlas")
        self.assertEqual(3, self.command("check")[0])
        self.assertEqual((0, ""), self.command())
        paths = check_bodies("Atlas")
        before = [path.stat().st_mtime_ns for path in paths]
        self.assertEqual((0, ""), self.command())
        self.assertEqual(before, [path.stat().st_mtime_ns for path in paths])

        edited = paths[0].read_bytes() + b"Manual edit\n"
        paths[0].write_bytes(edited)
        second = paths[1].read_bytes()
        select_tech("Deneb")
        self.assertEqual(3, self.command("check")[0])
        self.assertEqual(1, self.command()[0])
        backup, = (paths[0].parent / "instructions-backup").iterdir()
        self.assertEqual(edited, paths[0].read_bytes())
        self.assertEqual(edited, backup.read_bytes())
        self.assertEqual(second, paths[1].read_bytes())
        self.assertFalse((self.temp / "Deneb").exists())
        self.assertEqual(sources, {name: (self.masters / name).read_bytes() for name in sources})

    def test_job_title_errors_are_located_and_abort_before_writes_or_backups(self):
        protected = self.temp / "First" / "AGENTS.md"
        protected.parent.mkdir(parents=True)
        protected.write_bytes(b"Hand-written")
        for source, alias, error in (
            ("GEMINI.md", "Tech", "unknown"),
            ("GEMINI.md", "worker", "ambiguous"),
            ("rules.md", "Worker1", "unknown"),
        ):
            with self.subTest(source=source, alias=alias):
                path = self.masters / source
                original = path.read_bytes()
                marker = "${job_title." + alias + "}"
                path.write_text(f"Example\n  {marker}\n", encoding="utf-8")
                try:
                    for mode in ("check", "sync"):
                        result, response = self.command(mode)
                        self.assertEqual(1, result)
                        self.assertIn(f"{source}:2:3:", response)
                        self.assertIn(f"{error} job title reference {marker}", " ".join(response.split()))
                        self.assertEqual(b"Hand-written", protected.read_bytes())
                        self.assertEqual([protected], list(protected.parent.iterdir()))
                        self.assertFalse((self.temp / "Second").exists())
                finally:
                    path.write_bytes(original)

    def test_preserves_nested_braced_expressions_before_expanding_separate_tokens(self):
        for literal in (
            "${other.${name}}",
            "$${prefix:${name}}",
            "${job_title.${name}}",
            "${other:{${nested:${job_title.Missing}}}}",
            "${other:\n${name}\n}",
        ):
            with self.subTest(literal=literal):
                self.assertEqual(
                    f"{literal} Achilles and Hercules",
                    pane_instructions.render_names(
                        literal + " ${name} and ${job_title.Tech}",
                        self.masters / "rules.md", "Achilles", {"Tech": ["Hercules"]},
                    ),
                )
        self.assertEqual(
            "${unclosed:${name}\nAchilles",
            pane_instructions.render_names(
                "${unclosed:${name}\n${name}", self.masters / "rules.md", "Achilles", {},
            ),
        )

    def test_scratch_reference_renders_the_pane_scratch_directory(self):
        self.assertEqual("Use X:/s/Achilles for Achilles; $${scratch} stays literal.", pane_instructions.render_names(
            "Use ${scratch} for ${name}; $${scratch} stays literal.", self.masters / "rules.md", "Achilles", {},
            "X:/s/Achilles",
        ))
        with self.assertRaisesRegex(ValueError, r"rules\.md:1:5: \$\{scratch\} is not available"):
            pane_instructions.render_names("Use ${scratch}", self.masters / "rules.md", "Achilles", {})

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
                self.assertTrue((self.scratch / pane).is_dir())
        self.assertFalse((self.temp / "Console").exists())
        with patch.object(pane_instructions, "write_bytes") as writer:
            self.assertEqual(0, self.command()[0])
        writer.assert_not_called()
        self.assertEqual(0, self.command("check")[0])

    def test_rule17_shared_fixture_preserves_legacy_and_current_files(self):
        self.write_layout([{"template": "codex", "names": ["First", "Second"]}])
        sentinels = {
            self.temp / "First" / "temp" / "keep.txt": b"Legacy scratch",
            self.temp / "First" / "temp" / "instructions-backup" / "keep.bak": b"Legacy backup",
            self.scratch / "Second" / "keep.txt": b"Current scratch",
        }
        for path, content in sentinels.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)

        def snapshot():
            return {path.relative_to(self.temp): (path.stat().st_mtime_ns,
                    path.read_bytes() if path.is_file() else None) for path in self.temp.rglob("*")}

        before = snapshot()
        self.assertEqual(3, self.command("check")[0])
        self.assertEqual(before, snapshot())
        self.assertEqual(0, self.command()[0])
        panes = load_layout(self.layout, root=self.root).panes
        self.assertEqual([self.temp / "First", self.temp / "Second"], [Path(pane["cwd"]) for pane in panes])
        for name in ("First", "Second"):
            self.assertTrue((self.temp / name / "AGENTS.md").is_file())
            self.assertTrue((self.scratch / name).is_dir())
        self.assertEqual(0, self.command("check")[0])
        before = snapshot()
        self.assertEqual(0, self.command()[0])
        self.assertEqual(before, snapshot())

        for name in ("First", "Second"):
            instruction = self.temp / name / "AGENTS.md"
            edited = instruction.read_bytes() + name.encode() + b" hand edits\n"
            instruction.write_bytes(edited)
        before = snapshot()
        self.assertEqual(3, self.command("check")[0])
        self.assertEqual(before, snapshot())
        self.assertEqual(1, self.command()[0])
        for name in ("First", "Second"):
            instruction = self.temp / name / "AGENTS.md"
            backup, = (instruction.parent / "instructions-backup").iterdir()
            expected = before[instruction.relative_to(self.temp)][1]
            self.assertEqual(expected, instruction.read_bytes())
            self.assertEqual(expected, backup.read_bytes())
        self.assertEqual(sentinels, {path: path.read_bytes() for path in sentinels})

    def test_checks_missing_scratch_with_current_instructions_without_creating_it(self):
        self.assertEqual(0, self.command()[0])
        scratch = self.scratch / "First"
        scratch.rmdir()
        status, output = self.command("check")
        self.assertEqual(3, status)
        self.assertIn(f"Missing scratch directory: {scratch}", output)
        self.assertFalse(scratch.exists())
        self.assertEqual(0, self.command()[0])
        self.assertEqual(0, self.command("check")[0])

    def test_workspace_without_instructions_blocks_sync_on_unsafe_scratch(self):
        self.recipes["workspace-only"] = self.recipe
        self.write_catalog()
        self.write_layout([
            {"template": "codex", "name": "First"},
            {"template": "workspace-only", "name": "Second"},
        ])

        def snapshot(root):
            return {
                path.relative_to(root): (path.stat().st_mtime_ns, path.read_bytes() if path.is_file() else None)
                for path in root.rglob("*")
            }

        for mode in ("check", "sync"):
            with self.subTest(mode=mode):
                fixture = self.parent / mode
                app = fixture / self.root.name
                shutil.copytree(self.root, app)
                blocker = fixture / "Temp" / "Scratch" / "Second"
                blocker.parent.mkdir(parents=True)
                blocker.write_bytes(b"Operator file")
                before = snapshot(fixture)

                with (patch.object(launch_entry, "app_root", return_value=app),
                      patch.object(self, "layout", app / self.layout.name)):
                    status, output = self.command(mode)

                self.assertEqual(1, status, output)
                self.assertIn("".join(str(blocker).split()), "".join(output.split()))
                self.assertEqual(before, snapshot(fixture))
                self.assertFalse((fixture / "Temp" / "First").exists())
                self.assertFalse((fixture / "Temp" / "Second").exists())
                self.assertEqual(b"Operator file", blocker.read_bytes())

    def test_rejects_scratch_file_and_mixed_case_pane_name_before_writing(self):
        self.temp.mkdir()
        self.scratch.write_bytes(b"Operator file")
        for mode in ("check", "sync"):
            with self.subTest(mode=mode):
                status, output = self.command(mode)
                self.assertEqual(1, status)
                self.assertIn("working directory is not a directory", " ".join(output.split()), output)
                self.assertEqual([self.scratch], list(self.temp.iterdir()))
                self.assertEqual(b"Operator file", self.scratch.read_bytes())
        self.scratch.unlink()
        self.write_layout([{"template": "codex", "names": ["First", "sCrAtCh"]}])
        for mode in ("check", "sync"):
            with self.subTest(mode=mode):
                status, output = self.command(mode)
                self.assertEqual(1, status)
                self.assertIn("invalid pane workspace folder name", " ".join(output.split()), output)
                self.assertEqual([], list(self.temp.iterdir()))

    def test_new_pane_and_rule_change_leave_scratch_untouched(self):
        self.assertEqual(0, self.command()[0])
        scratch = self.scratch / "First" / "working.txt"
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
        self.assertFalse((self.scratch / workspace.name).exists())
        status, output = self.command()
        self.assertEqual(1, status)
        self.assertIn(str(hand_authored), output)
        backup_dir = workspace / "instructions-backup"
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
                    self.assertFalse((self.scratch / workspace.name).exists())
                    self.assertTrue(destination.is_junction())
                    self.assertEqual([original], list(outside.iterdir()))
                    self.assertEqual(b"Outside the pane workspace", original.read_bytes())
        finally:
            destination.rmdir()

    @unittest.skipUnless(os.name == "nt", "Windows junction")
    def test_rejects_backup_junction_before_creating_more_workspaces(self):
        workspace = self.temp / "First"
        workspace.mkdir(parents=True)
        (workspace / "AGENTS.md").write_bytes(b"Protected")
        outside = self.parent / "outside"
        outside.mkdir()
        junction = workspace / "instructions-backup"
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
        self.assertEqual({"AGENTS.md"}, {path.name for path in workspace.iterdir()})
        self.assertTrue((self.scratch / "First").is_dir())

    def test_explicit_config_required(self):
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
            launch_entry.main(["--sync-instructions"])
        self.assertEqual(2, error.exception.code)
