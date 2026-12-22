"""Prepare and validate an isolated managed-pane profile without launching any AI CLI."""

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from backend import launch_entry
from backend.jsonc import Document
from backend.layout_config import LayoutConfigError, load_layout
from tests._test_paths import ROOT, TEMP
from tests.layout_fixture import write_layout


@unittest.skipUnless(os.name == "nt", "the workspace fixture checks Windows path and junction behavior")
class PaneWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.parent = Path(self.enterContext(TemporaryDirectory(dir=TEMP))).resolve()
        self.root = self.parent / "TermGrid"
        config = self.root / "config"
        config.mkdir(parents=True)
        shutil.copyfile(ROOT / "config" / "default.template.jsonc", config / "default.template.jsonc")
        self.temp = self.parent / "Temp"
        self.scratch = self.temp / "Scratch"
        self.layout = write_layout(
            self.parent, [{"workspace": "Test", "panes": [
                {"name": "Console", "template": "terminal"},
                {"name": "First", "template": "codex-worker"},
                {"name": "Second", "template": "codex-worker"},
            ]}], recipes={
                "terminal": {"executable": sys.executable, "role": "shell", "cwd": str(self.parent)},
                "codex-worker": {"executable": sys.executable, "paneWorkspace": True,
                                 "cwd": "${APP}/../Temp/${name}"},
            },
        )
        self.enterContext(patch.object(launch_entry, "app_root", return_value=self.root))
        self.enterContext(patch.dict("sys.modules", {"backend.launcher": None}))

    def prepare(self):
        return launch_entry.main(["--config", str(self.layout), "--prepare-workspaces"])

    def test_session_add_and_rename_prepare_only_the_new_workspace_after_validation(self):
        from backend.layout_runtime import LayoutConflict, LayoutRuntime

        self.assertEqual(0, self.prepare())
        runtime = LayoutRuntime(self.layout, self.root)
        raw = runtime.pane_add(runtime.config.workspaces[0]["id"], None,
                               {"template": "codex-worker", "name": "codex2", "id": "agent"})
        with self.assertRaises(LayoutConflict):
            runtime.commit(raw, validate=Mock(side_effect=LayoutConflict("busy")))
        self.assertFalse((self.temp / "codex2").exists())
        runtime.commit(raw)
        self.assertTrue((self.scratch / "codex2").is_dir())
        note = self.temp / "codex2" / "AGENTS.md"
        note.write_bytes(b"keep")
        agent = next(pane for pane in runtime.config.panes if pane["id"] == "agent")
        runtime.commit(runtime.pane_update(agent, {"name": "codex3"}))
        self.assertTrue((self.temp / "codex3").is_dir())
        self.assertTrue((self.scratch / "codex3").is_dir())
        self.assertEqual(note.read_bytes(), b"keep")

    def test_chat_first_is_session_only(self):
        from backend.layout_runtime import LayoutRuntime

        runtime = LayoutRuntime(self.layout, self.root, allow_missing_workspaces=True)
        original = self.layout.read_bytes()
        runtime.open_chat_first("${APP}")
        self.assertEqual(len(runtime.config.workspaces), 1)
        runtime.open_chat_first("War Room")
        runtime.open_chat_first("Another default")
        self.assertEqual([s["name"] for s in runtime.config.workspaces], ["War Room", "Test"])
        self.assertEqual(runtime.config.workspaces[0]["url"], "termgrid://aichat")
        self.assertEqual(runtime.config.settings["activeWorkspaceId"], runtime.config.workspaces[0]["id"])
        runtime.save_session(runtime.disk_config, runtime.last_selection)
        restored = LayoutRuntime(self.layout, self.root, allow_missing_workspaces=True)
        restored.skip_restored_chat()
        self.assertEqual([s["name"] for s in restored.config.workspaces], ["Test"])
        self.assertEqual(restored.config.settings["activeWorkspaceId"], restored.config.workspaces[0]["id"])
        restored.open_chat_first("test")
        self.assertEqual(restored.config.workspaces[0]["name"], "test-2")
        self.assertEqual(self.layout.read_bytes(), original)

    def test_team_launch_keeps_builder_after_selected_meeting_space(self):
        from backend.layout_runtime import LayoutRuntime

        runtime = LayoutRuntime(self.layout, self.root, allow_missing_workspaces=True)
        original = self.layout.read_bytes()
        runtime.open_team_workspaces("Clubhouse")
        runtime.open_team_workspaces("Clubhouse")
        spaces = runtime.config.workspaces
        self.assertEqual([s["name"] for s in spaces], ["Clubhouse", "Team Builder", "Test"])
        self.assertEqual(runtime.config.settings["activeWorkspaceId"], spaces[0]["id"])
        runtime.open_team_workspaces(None)
        self.assertEqual([s["name"] for s in runtime.config.workspaces], ["Team Builder", "Test"])
        self.assertEqual(self.layout.read_bytes(), original)

    def test_hidden_meeting_rename_survives_other_workspace_edits(self):
        from backend.layout_runtime import LayoutRuntime

        self.assertEqual(0, self.prepare())

        def launch(space):
            runtime = LayoutRuntime(self.layout, self.root)
            runtime.open_team_workspaces(space)
            return runtime

        def rename(runtime, index, name):
            settings = runtime.settings()
            settings["workspaces"][index]["name"] = name
            runtime.commit(runtime.settings_update(settings))

        rename(launch("Clubhouse"), 0, "Personal")
        hidden = launch(None)
        rename(hidden, 1, "Work")
        self.assertEqual([s["name"] for s in hidden.config.workspaces], ["Team Builder", "Work"])
        self.assertEqual([s["name"] for s in launch("Clubhouse").config.workspaces],
                         ["Personal", "Team Builder", "Work"])

    def test_prepares_named_ai_panes_and_preserves_workspace_guidance(self):
        self.assertEqual(0, launch_entry.main(["--config", str(self.layout), "--validate"]))
        self.assertFalse(self.temp.exists())

        self.assertEqual(0, self.prepare())
        self.assertEqual(0, launch_entry.main(["--config", str(self.layout), "--validate"]))
        panes = load_layout(self.layout, root=self.root).panes
        self.assertEqual({"First", "Second", "Scratch"}, {path.name for path in self.temp.iterdir()})
        self.assertEqual({"First", "Second"}, {path.name for path in self.scratch.iterdir()})
        self.assertEqual({"Console": self.parent, "First": self.temp / "First", "Second": self.temp / "Second"},
                         {pane["title"]: Path(pane["cwd"]) for pane in panes})

        for name in ("First", "Second"):
            (self.temp / name / "AGENTS.md").write_text(f"Guidance for {name}", encoding="utf-8")
        scratch = self.scratch / "Second" / "keep.txt"
        scratch.write_bytes(b"Keep scratch")
        self.assertEqual(0, self.prepare())
        self.assertEqual(b"Keep scratch", scratch.read_bytes())
        for name in ("First", "Second"):
            pane = next(pane for pane in panes if pane["title"] == name)
            result = subprocess.run(
                [sys.executable, "-I", "-c", "from pathlib import Path; print(Path('AGENTS.md').read_text())"],
                cwd=pane["cwd"], creationflags=subprocess.CREATE_NO_WINDOW, capture_output=True,
                text=True, check=True, timeout=10,
            )
            self.assertEqual(f"Guidance for {name}", result.stdout.strip())

    def test_rejects_unsafe_name_and_cwd_override_before_writing(self):
        document = Document(self.layout).root.value
        entries = document["workspaces"][0]["panes"]
        for name, override, error in (
            ("../outside", {}, "invalid pane workspace"),
            ("nested/../c9", {}, "invalid pane workspace"),
            ("COM1.txt", {}, "invalid pane workspace"),
            ("c9.", {}, "invalid pane workspace"),
            ("c9:stream", {}, "invalid pane workspace"),
            ("sCrAtCh", {}, "invalid pane workspace"),
            ("c9", {"cwd": str(self.parent / "outside")}, "pane workspace must use"),
            ("c9", {"paneWorkspace": False}, "can only be set in a catalog"),
        ):
            with self.subTest(name=name, override=override):
                entries[-1] = {"name": name, "template": "codex-worker", **override}
                self.layout.write_text(json.dumps(document), encoding="utf-8")
                with self.assertRaisesRegex(LayoutConfigError, error):
                    load_layout(self.layout, root=self.root, prepare_workspaces=True)
                self.assertFalse(self.temp.exists())

    def test_rejects_directory_junctions_in_each_workspace_component(self):
        target = self.parent / "outside"
        target.mkdir()
        for link in (self.temp, self.temp / "Second", self.scratch, self.scratch / "Second"):
            with self.subTest(link=link):
                link.parent.mkdir(parents=True, exist_ok=True)
                subprocess.run(
                    [os.environ["COMSPEC"], "/d", "/c", "mklink", "/J", str(link), str(target)],
                    creationflags=subprocess.CREATE_NO_WINDOW, capture_output=True, check=True, timeout=10,
                )
                try:
                    with self.assertRaisesRegex(LayoutConfigError, "symlink or junction"):
                        load_layout(self.layout, root=self.root, prepare_workspaces=True)
                    self.assertEqual([], list(target.iterdir()))
                    self.assertFalse((self.temp / "First").exists())
                finally:
                    link.rmdir()

    def test_rejects_regular_files_in_scratch_paths_before_preparing_any_pane(self):
        for path in (self.scratch, self.scratch / "Second"):
            with self.subTest(path=path):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"Operator file")
                try:
                    with self.assertRaisesRegex(LayoutConfigError, "working directory is not a directory"):
                        load_layout(self.layout, root=self.root, prepare_workspaces=True)
                    self.assertEqual(b"Operator file", path.read_bytes())
                    self.assertFalse((self.temp / "First").exists())
                    self.assertFalse((self.temp / "Second").exists())
                finally:
                    path.unlink()
