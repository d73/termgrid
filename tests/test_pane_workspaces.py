"""Prepare and validate the shipped dChatroom profile without launching any AI CLI."""

import json
import os
import shutil
import subprocess
import sys
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend import launch_entry
from backend.jsonc import Document
from backend.layout_config import LayoutConfigError, load_layout
from tests._test_paths import ROOT, TEMP


@unittest.skipUnless(os.name == "nt", "the shipped dChatroom profile targets Windows")
class PaneWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.parent = Path(self.enterContext(TemporaryDirectory(dir=TEMP))).resolve()
        self.root = self.parent / "TermGrid"
        config = self.root / "config"
        config.mkdir(parents=True)
        self.temp = self.parent / "Temp"
        self.layout = self.root / "dchatroom.jsonc"
        shutil.copyfile(ROOT / "dchatroom.jsonc", self.layout)
        shutil.copyfile(ROOT / "config" / "default.jsonc", config / "default.jsonc")
        shutil.copytree(ROOT / "config" / "dChatroom", config / "dChatroom")
        self.dchatroom = self.parent / "dChatroom"
        for required in (".venv/Scripts/python.exe", "wrapper.py",
                         "dchatroom/wrappers/wrapper_pty.py", "dchatroom/common/pty_bridge.py",
                         "dchatroom/wrappers/pty_activity.py"):
            path = self.dchatroom / required
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        self.enterContext(patch.object(launch_entry, "app_root", return_value=self.root))
        self.enterContext(patch.dict("sys.modules", {"backend.launcher": None}))

    def prepare(self):
        return launch_entry.main(["--config", str(self.layout), "--prepare-workspaces"])

    def test_prepares_named_ai_panes_and_preserves_workspace_guidance(self):
        stderr = StringIO()
        with redirect_stderr(stderr):
            self.assertEqual(1, launch_entry.main(["--config", str(self.layout), "--validate"]))
        self.assertIn("working directory does not exist", " ".join(stderr.getvalue().split()))
        self.assertFalse(self.temp.exists())

        self.assertEqual(0, self.prepare())
        self.assertEqual(0, launch_entry.main(["--config", str(self.layout), "--validate"]))
        panes = load_layout(self.layout, root=self.root).panes
        consoles = {"Powershell A", "PowerShell B"}
        ai_names = {"Claude", "daVinci", "Prime", *(f"c{i}" for i in range(1, 9))}
        self.assertEqual(ai_names, {path.name for path in self.temp.iterdir()})
        for pane in panes:
            name = pane["title"]
            if name in consoles:
                self.assertEqual(self.parent, Path(pane["cwd"]))
                self.assertNotIn("--inherit-cwd", pane["command"])
                continue
            self.assertEqual(self.temp / name, Path(pane["cwd"]))
            self.assertTrue((self.temp / name / "temp").is_dir())
            args = pane["command"][2:]
            wrapper_args = args[:args.index("--")] if "--" in args else args
            self.assertIn("--inherit-cwd", wrapper_args)
            self.assertEqual(name, wrapper_args[wrapper_args.index("--name") + 1])

        for name in ("c1", "c2"):
            (self.temp / name / "AGENTS.md").write_text(f"Guidance for {name}", encoding="utf-8")
        scratch = self.temp / "c1" / "temp" / "scratch.txt"
        scratch.write_text("keep", encoding="utf-8")
        self.assertEqual(0, self.prepare())
        self.assertEqual("keep", scratch.read_text(encoding="utf-8"))
        for name in ("c1", "c2"):
            pane = next(pane for pane in panes if pane["title"] == name)
            result = subprocess.run(
                [sys.executable, "-I", "-c", "from pathlib import Path; print(Path('AGENTS.md').read_text())"],
                cwd=pane["cwd"], creationflags=subprocess.CREATE_NO_WINDOW, capture_output=True,
                text=True, check=True, timeout=10,
            )
            self.assertEqual(f"Guidance for {name}", result.stdout.strip())

    def test_rejects_unsafe_name_and_cwd_override_before_writing(self):
        document = Document(self.layout).root.value
        entries = document["workspaces"][2]["panes"]
        for name, override, error in (
            ("../outside", {}, "invalid pane workspace"),
            ("nested/../c9", {}, "invalid pane workspace"),
            ("COM1.txt", {}, "invalid pane workspace"),
            ("c9.", {}, "invalid pane workspace"),
            ("c9:stream", {}, "invalid pane workspace"),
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
        for link in (self.temp, self.temp / "c2", self.temp / "c2" / "temp"):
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
                    self.assertFalse((self.temp / "Claude").exists())
                finally:
                    link.rmdir()
