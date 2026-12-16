"""Offline characterization of existing profiles before adding the team editor."""

import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend import pane_instructions
from backend.layout_config import LayoutConfigError, load_layout
from backend.rules_file_lookup import lookup_rules_file
from tests._test_paths import ROOT, TEMP


class OnboardingBaselineTests(unittest.TestCase):
    def setUp(self):
        parent = Path(self.enterContext(TemporaryDirectory(dir=TEMP))).resolve()
        self.root = parent / "TermGrid"
        self.config = self.root / "config"
        shutil.copytree(ROOT / "tests/fixtures/onboarding", self.config)
        for name in ("default.jsonc", "default.template.jsonc"):
            shutil.copyfile(ROOT / "config" / name, self.config / name)

        # Satisfy the real catalog's file checks without installing or invoking anything.
        for relative in ("pwsh.exe", "cmd.exe", "aiChat/.venv/Scripts/python.exe",
                         "aiChat/wrapper.py", "aiChat/aichat/wrappers/wrapper_pty.py",
                         "aiChat/aichat/common/pty_bridge.py", "aiChat/aichat/wrappers/pty_activity.py"):
            path = parent / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch(mode=0o755)
        self.env = {"PATH": str(parent), "COMSPEC": str(parent / "cmd.exe"),
                    "USERPROFILE": str(parent), "LOCALAPPDATA": str(parent)}
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("unexpected process")))

    def preview(self, profile, *, source=None):
        return load_layout(self.config / profile / "start.jsonc", root=self.root,
                           environ=self.env, allow_missing_workspaces=True, source=source)

    def test_trio_wrapper_arguments_and_instruction_destinations(self):
        layout = self.preview("Trio")
        self.assertFalse(layout.startup_cmd)
        self.assertEqual(["AI"], [w["name"] for w in layout.workspaces])
        expected = [
            ("Claude", "claude", "Reviewer", "CLAUDE.md", "fixture-claude"),
            ("Agy", "antigravity", "Artist", "GEMINI.md", "fixture-agy"),
            ("Codex", "codex", "Architect", "AGENTS.md", "fixture-codex"),
        ]
        for pane, (name, provider, title, destination, model) in zip(layout.panes, expected, strict=True):
            args = pane["command"][2:]
            self.assertEqual([provider, "--name", name, "--role", title, "--inherit-cwd", "--"], args[:7])
            self.assertEqual(1, args.count("--"))
            self.assertEqual(model, args[args.index("--model") + 1])
            mapping = layout.catalog.instruction_fields(pane)
            self.assertEqual(title + ".md", mapping["master"].value)
            self.assertEqual(destination, mapping["destination"].value)
        self.assertIn('model_reasoning_effort="medium"', layout.panes[-1]["command"])
        self.assertFalse((self.root.parent / "Temp").exists())

    def test_chat_rules_and_role_exports_are_not_instruction_masters(self):
        directory = self.config / "Trio"
        rules = directory / "rules.txt"
        rules.write_text("Chat only", encoding="utf-8")
        exports = directory / "Agent_Instructions"
        exports.mkdir()
        layout = self.preview("Trio")
        for pane in layout.panes:
            (exports / (pane["job_title"] + ".md")).write_text("Export", encoding="utf-8")
        self.assertEqual(rules, lookup_rules_file(layout.path))
        with self.assertRaisesRegex(ValueError, "rules[.]md"):
            pane_instructions.plan(layout)
        (directory / "rules.md").write_text("Agreement", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Reviewer[.]md"):
            pane_instructions.plan(layout)
        for pane in layout.panes:
            (directory / (pane["job_title"] + ".md")).write_text("Hello ${name}", encoding="utf-8")
        with patch.object(pane_instructions, "master_revision", return_value="unversioned"):
            plan = pane_instructions.plan(layout)
        for item, pane in zip(plan, layout.panes, strict=True):
            self.assertTrue(item.desired.endswith(f"Hello {pane['title']}\n\nAgreement\n".encode()))
            self.assertFalse(item.destination.exists())

    def test_large_profiles_reuse_worker_paths_and_keep_distinct_dependencies(self):
        for profile, count in (("4-Grandmasters", 4), ("5-Gods", 5)):
            layout = self.preview(profile)
            self.assertEqual("./fixture-only.exe", layout.startup_cmd[0])
            self.assertIsNone(lookup_rules_file(layout.path))
            self.assertEqual(["Consoles", "Leaders", "Workers"], [w["name"] for w in layout.workspaces])
            self.assertEqual([2, count, 8], [len(w["layout"]) for w in layout.workspaces])
            self.assertEqual(["shell", "shell"], [p["kind"] for p in layout.panes[:2]])
            effort = "medium" if count == 4 else "high"
            self.assertIn(f'model_reasoning_effort="{effort}"', layout.panes[1 + count]["command"])
            workers = layout.panes[2 + count:]
            self.assertEqual(["Builder"] * 5 + ["QA", "QA", "Support"], [p["job_title"] for p in workers])
            for i, pane in enumerate(workers, 1):
                self.assertEqual((f"Worker{i}", f"a{i}"), (pane["id"], pane["title"]))
                self.assertIn(pane["id"], layout.workspaces[2]["layout"])
                self.assertEqual([layout.panes[1 + count]["id"]], pane["readyAfter"])
                self.assertEqual(1, pane["command"].count("--"))
                temp = self.root.parent / "Temp"
                self.assertEqual(temp / f"a{i}", Path(pane["cwd"]))
                args = pane["command"]
                self.assertEqual(temp / "Scratch" / f"a{i}", Path(args[args.index("--add-dir") + 1]))
        self.assertFalse((self.root.parent / "Temp").exists())

    def test_case_variant_with_distinct_pane_id_is_still_a_duplicate(self):
        source = (self.config / "4-Grandmasters/start.jsonc").read_text(encoding="utf-8")
        with self.assertRaisesRegex(LayoutConfigError, "duplicate pane name or ID"):
            self.preview("4-Grandmasters", source=source.replace('"a2"', '"A1"'))

    def test_missing_wrapper_blocks_even_a_workspace_free_preview(self):
        (self.root.parent / "aiChat/wrapper.py").unlink()
        with self.assertRaisesRegex(LayoutConfigError, "required path does not exist"):
            self.preview("Trio")
