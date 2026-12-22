"""Import real layout shapes into disposable managed teams without executing commands."""

import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.team_activation import validate_profile
from backend.team_import import inspect_source, read_source, sources
from backend.team_operations import create_team, edit_team
from backend.team_profiles import instruction_plan, offline_layout, profile_files
from backend.team_retirement import retire_agent
from backend.team_store import TeamConflict, TeamStore
from tests._test_paths import ROOT, TEMP


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(dir=TEMP))).resolve() / "TermGrid"
        self.config = self.root / "config"
        shutil.copytree(ROOT / "tests/fixtures/onboarding", self.config)
        shutil.copyfile(ROOT / "config/default.template.jsonc", self.config / "default.template.jsonc")
        self.store = TeamStore(self.root)
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("unexpected launch")))

    def save(self, data, prefix=""):
        state = self.store.snapshot()
        directory = state["directory"]
        name = data["name"]
        team = directory["teams"][name] = data["team"]
        rename = {n: prefix + n if n.startswith("a") else n for n in data["agents"]}
        for key in ("members", "positions", "paneIds"):
            team[key] = {rename[n]: value for n, value in team[key].items()}
        directory["agents"].update({rename[n]: value for n, value in data["agents"].items()})
        receipt = {k: data[k] for k in ("source", "revision")}
        create_team(self.store, directory, name, state["revision"], receipt=receipt)
        saved = self.store.snapshot()["directory"]
        files = profile_files(saved, name)
        layout = offline_layout(self.store, self.store.profile_folder(name), files)
        self.assertEqual(name, validate_profile(self.root, layout))
        return layout

    def test_both_large_layouts_keep_consoles_dependencies_and_sources(self):
        originals = {f: f.read_bytes() for f in self.config.rglob("*.jsonc")}
        for count, name, prefix in [(4, "4-Grandmasters", ""), (5, "5-Gods", "Gods-")]:
            source = name + "/start.jsonc"
            original = read_source(self.store, source)
            data = inspect_source(self.store, source)
            self.assertTrue(data["startup"])
            self.assertTrue(all(m["reportsTo"] is None for m in data["team"]["members"].values()))
            if prefix:
                with self.assertRaisesRegex(ValueError, "already belongs"):
                    self.save(inspect_source(self.store, source))
            layout = self.save(data, prefix)
            self.assertEqual(original.settings, layout.settings)
            self.assertFalse(layout.startup_cmd)
            self.assertEqual(original.panes[:2], layout.panes[:2])
            self.assertEqual(count + 8, len(instruction_plan(self.store, layout, name)))
            for index, pane in enumerate(layout.panes[count + 2:], 1):
                member = f"{prefix}a{index}"
                self.assertEqual((member, f"Worker{index}"), (pane["title"], pane["id"]))
                self.assertEqual([f"Lead{count}_{count}"], pane["readyAfter"])
                self.assertEqual(self.root.parent / "Temp" / member, Path(pane["cwd"]))
                self.assertIn(member, pane["command"])
                self.assertIn("--approve-for-me", pane["command"])
                self.assertEqual(1, pane["command"].count("--"))
        self.assertFalse((self.root.parent / "Temp").exists())
        for path, content in originals.items():
            self.assertEqual(content, path.read_bytes())

    def test_edit_provider_and_title_before_first_save_preserves_pane_binding(self):
        source = "4-Grandmasters/start.jsonc"
        data = inspect_source(self.store, source)
        original = (self.config / source).read_bytes()
        data["agents"]["a1"] = {"ai": "claude", "model": "fixture-new", "effort": "high"}
        data["team"]["members"]["a1"]["jobTitle"] = "Reviewer"
        layout = self.save(data, "New-")
        worker = next(pane for pane in layout.panes if pane["id"] == "Worker1")
        self.assertEqual(("New-a1", "Reviewer"), (worker["title"], worker["job_title"]))
        self.assertEqual(["Lead4_4"], worker["readyAfter"])
        self.assertEqual(["--model", "fixture-new", "--effort", "high"], worker["command"][-4:])
        self.assertNotIn("--approve-for-me", worker["command"])
        self.assertEqual(original, (self.config / source).read_bytes())

    def test_edited_import_cannot_rewrite_dependencies(self):
        data = inspect_source(self.store, "4-Grandmasters/start.jsonc")
        slot = data["team"]["paneIds"]["a1"]
        data["team"]["imported"]["panes"][slot]["readyAfter"] = []
        with self.assertRaisesRegex(TeamConflict, "changed"):
            self.save(data)
        self.assertFalse(self.store.path.exists())

    def test_import_preserves_host_choices(self):
        path = self.config / "Trio/start.jsonc"
        source = path.read_text(encoding="utf-8").replace('"workspace": "AI"', '"workspace": "AI", "type": "chrome"')
        entry = '{"workspace":"Chat","type":"webview2","url":"https://example.com"}'
        path.write_text(source.replace('"workspaces": [', '"workspaces": [' + entry + ','), encoding="utf-8")
        layout = self.save(inspect_source(self.store, "Trio/start.jsonc"))
        self.assertEqual([space["host"] for space in layout.workspaces], ["webview2", "chrome"])
        self.assertEqual(layout.workspaces[0]["type"], "web")
        self.assertEqual(len(layout.panes), 3)

    def test_import_preserves_web_workspace(self):
        path = self.config / "Trio/start.jsonc"
        source = path.read_text(encoding="utf-8")
        entry = '{"workspace":"Room","type":"web","url":"http://localhost","port":8765}'
        path.write_text(source.replace('"workspaces": [', '"workspaces": [' + entry + ','),
                        encoding="utf-8")
        layout = self.save(inspect_source(self.store, "Trio/start.jsonc"))
        self.assertEqual(layout.workspaces[0]["type"], "web")
        self.assertEqual(layout.workspaces[0]["url"], "http://localhost:8765")
        self.assertEqual(layout.workspaces[0]["layout"], {})
        self.assertEqual(len(layout.panes), 3)

    def test_trio_shipped_folder_is_independent_after_save(self):
        folder = self.config / "layouts/Trio"
        folder.parent.mkdir()
        shutil.copytree(self.config / "Trio", folder)
        file = folder / "start.jsonc"
        file.write_text(file.read_text(encoding="utf-8").replace("/config/Trio", "/config/layouts/Trio"),
                        encoding="utf-8")
        source = "layouts/Trio/start.jsonc"
        self.assertIn(source, sources(self.store))
        layout = self.save(inspect_source(self.store, source))
        self.assertEqual(["Claude", "Agy", "Codex"], [p["title"] for p in layout.panes])
        file.write_bytes(b"invalid")
        state = self.store.snapshot()
        value = state["directory"]
        value["teams"]["Trio"]["members"]["Claude"]["instructions"] = "Review the patch."
        args = self.store, value, "Trio", state["revision"]
        summary = edit_team(*args)
        self.assertEqual([str(layout.path.with_name("member-1.md"))], summary["files"])
        edit_team(*args, confirm=summary)

    def test_leave_temporarily_omits_dependency_and_preserves_seats(self):
        name = "4-Grandmasters"
        before = self.save(inspect_source(self.store, name + "/start.jsonc"))
        state = self.store.snapshot()
        value = state["directory"]
        revision = state["revision"]
        for status in ("on_leave", "active"):
            value["agents"]["Lead4_4"]["status"] = status
            args = self.store, value, name, revision
            revision = edit_team(*args, confirm=edit_team(*args))["revision"]
            after = offline_layout(self.store, before.path.parent, profile_files(value, name))
            worker = next(p for p in after.panes if p["id"] == "Worker1")
            if status == "on_leave":
                self.assertNotIn("readyAfter", worker)
                self.assertEqual(before.workspaces[2], after.workspaces[2])
                self.assertNotIn("Lead4_4", after.workspaces[1]["layout"])
            else:
                self.assertEqual(before.panes, after.panes)
                self.assertEqual(before.workspaces, after.workspaces)

    def test_retire_imported_leader(self):
        name = "4-Grandmasters"
        before = self.save(inspect_source(self.store, name + "/start.jsonc"))
        args = self.store, "Lead4_4", self.store.snapshot()["revision"]
        retire_agent(*args, confirm=retire_agent(*args), typed_name="Lead4_4")
        files = profile_files(self.store.snapshot()["directory"], name)
        after = offline_layout(self.store, before.path.parent, files)
        self.assertNotIn("readyAfter", next(p for p in after.panes if p["id"] == "Worker1"))
        self.assertEqual(before.workspaces[2], after.workspaces[2])
        self.assertEqual(name, validate_profile(self.root, after))

    def test_rejects_stale_inputs_and_unlisted_paths(self):
        for source in ["../Trio/start.jsonc", "teams/Trio/start.jsonc", str(self.config / "Trio/start.jsonc")]:
            with self.assertRaisesRegex(ValueError, "local start"):
                inspect_source(self.store, source)
        for file in ["start.jsonc", "config.jsonc", "default.template.jsonc"]:
            data = inspect_source(self.store, "Trio/start.jsonc")
            folder = self.config if file.startswith("default") else self.config / "Trio"
            with (folder / file).open("ab") as stream:
                stream.write(b"\n// External edit")
            with self.assertRaisesRegex(TeamConflict, "changed"):
                self.save(data)
        self.assertFalse(self.store.path.exists())
        self.assertFalse((self.config / "teams").exists())

    def test_unsupported_options_are_identified(self):
        catalog = self.config / "Trio/config.jsonc"
        catalog.write_text(catalog.read_text(encoding="utf-8").replace('"--model"', '"--custom"'), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Claude.*--custom"):
            inspect_source(self.store, "Trio/start.jsonc")
        self.assertFalse(self.store.path.exists())
