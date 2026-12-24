"""Compile, save and activate Trio without any real providers or personal profiles."""

import asyncio
import os
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from backend import app_factory, service
from backend.app_factory import lifespan
from backend.instruction_sync import sync_instructions
from backend.layout_config import load_layout
from backend.team_activation import TeamLease
from backend.team_operations import create_team, preflight_team
from backend.team_profiles import preview
from backend.team_store import TeamConflict, TeamStore
from tests._test_paths import ROOT, TEMP


class TeamProfileTests(unittest.TestCase):
    def setUp(self):
        parent = Path(self.enterContext(TemporaryDirectory(dir=TEMP))).resolve()
        self.root = parent / "TermGrid"
        self.workspace = parent / "Temp"
        config = self.root / "config"
        config.mkdir(parents=True)
        shutil.copyfile(ROOT / "config/default.template.jsonc", config / "default.template.jsonc")
        self.store = TeamStore(self.root)
        self.value = {"version": 1, "agents": {
            "Claude": {"ai": "claude", "model": "fixture-claude", "effort": "high"},
            "Agy": {"ai": "agy"}, "Codex": {"ai": "codex", "model": "fixture-codex", "effort": "medium"},
        }, "teams": {"Trio": {"agreement": "Keep ${APP} literal.", "order": ["Codex", "Claude", "Agy"], "members": {
            "Claude": {"jobTitle": "Reviewer", "reportsTo": "Codex"},
            "Agy": {"jobTitle": "Artist", "reportsTo": "Codex"},
            "Codex": {"jobTitle": "Architect", "instructions": "Review the plan."},
        }}}}

    def test_meeting_space_is_optional_and_checked_before_save(self):
        team = self.value["teams"]["Trio"]
        for invalid in ("", "   ", " room ", "a" * 41, "bad\nname", "${APP}", 12):
            team["meetingSpace"] = invalid
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.store.preview(self.value)
        team["meetingSpace"] = "Review room"
        create_team(self.store, self.value, "Trio", "new")
        self.assertEqual(self.store.snapshot()["directory"]["teams"]["Trio"]["meetingSpace"], "Review room")

    def test_save_creates_both_components(self):
        template = self.root.parent / "aiChat/config/config.toml"
        template.parent.mkdir(parents=True)
        template.write_bytes(b"[server]")
        create_team(self.store, self.value, "Trio", "new")
        grid = self.store.profile_folder("Trio")
        self.assertTrue((grid / "start.jsonc").is_file())
        self.assertEqual((grid.parent / "aiChat/config/settings.json").read_bytes(), b"{}")

    def install_stubs(self):
        for name in (".venv/Scripts/python.exe", "wrapper.py", "aichat/wrappers/managed.py",
                     "aichat/common/pty_bridge.py"):
            path = self.root.parent / "aiChat" / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.touch()

    def test_preflight_compiles_once_without_building_preview(self):
        from backend import team_profiles

        create_team(self.store, self.value, "Trio", "new")
        self.install_stubs()
        with (patch.object(team_profiles, "providers", return_value=dict.fromkeys(["agy", "codex", "claude"], True)),
              patch.object(team_profiles, "InstructionGenerator", wraps=team_profiles.InstructionGenerator) as build,
              patch.object(team_profiles, "offline_layout", side_effect=AssertionError("preview during launch"))):
            preflight_team(self.store, "Trio")
        build.assert_called_once()

    def test_preview_save_reload_launch_and_instruction_conflict(self):
        with patch("subprocess.Popen", side_effect=AssertionError("unexpected launch")):
            folder, _, members = preview(self.store, self.value, "Trio")
            self.assertFalse(folder.exists())
            result = create_team(self.store, self.value, "Trio", "new")
            self.assertEqual(result["members"], members)
            self.assertEqual([p["destination"] for p in members], ["AGENTS.md", "CLAUDE.md", "GEMINI.md"])
            self.assertEqual(self.store.snapshot()["directory"], self.value)
            self.assertFalse(self.workspace.exists())
            with patch("backend.team_profiles.providers", return_value={}), self.assertRaisesRegex(ValueError, "PATH"):
                preflight_team(self.store, "Trio")
            self.install_stubs()
            layout = load_layout(result["path"], root=self.root)
            self.assertEqual(["Codex", "Claude", "Agy"], [p["title"] for p in layout.panes])
            self.assertEqual(["codex", "claude", "agy"], [p["managedAgent"] for p in layout.panes])
            self.assertEqual([1, 1, 0], [p["command"].count("--") for p in layout.panes])
            self.assertIn('model_reasoning_effort="medium"', layout.panes[0]["command"])
            self.assertEqual([p["rect"] for p in members], list(layout.workspaces[0]["layout"].values()))
            detected = dict.fromkeys(["agy", "claude", "codex"], True)
            with patch("backend.team_profiles.providers", return_value=detected):
                self.assertEqual(preflight_team(self.store, "Trio").path, layout.path)
            lease = TeamLease(self.root)
            lease.acquire(layout)
            try:
                self.assertEqual(0, sync_instructions(layout.path, self.root, check=True))
                for member in members:
                    output = self.workspace / member["name"] / member["destination"]
                    self.assertEqual(output.read_text(encoding="utf-8").split("\n", 1)[1], member["text"])
                    self.assertIn("${APP}", member["text"])
            finally:
                lease.release([])
            conflict = self.workspace / "Agy/GEMINI.md"
            conflict.write_text("external edit", encoding="utf-8")
            with self.assertRaisesRegex(TeamConflict, "local changes"):
                lease.acquire(layout)
            self.assertEqual(conflict.read_text(encoding="utf-8"), "external edit")
            self.assertIsNone(self.store.snapshot()["activeTeam"])

    def test_standalone_session_blocks_launch_before_instruction_writes(self):
        create_team(self.store, self.value, "Trio", "new")
        (self.store.data / "standalone").mkdir()
        with (patch("backend.instance.live_records") as records, patch("backend.control.start") as start,
              self.assertRaisesRegex(TeamConflict, "running CODEX")):
            records.return_value = [SimpleNamespace(request=lambda _: {
                "panes": [{"name": "CODEX", "status": "running"}]})]
            preflight_team(self.store, "Trio")
        start.assert_not_called()
        self.assertFalse(self.workspace.exists())

    def test_failed_directory_commit_rolls_back_created_profile(self):
        with patch("backend.team_store.write_bytes", side_effect=OSError("disk full")), self.assertRaises(OSError):
            create_team(self.store, self.value, "Trio", "new")
        self.assertFalse(self.store.path.exists())
        self.assertFalse((self.store.profile_folder("Trio")).exists())

    def test_real_service_lifespan_has_approved_files_before_automatic_start(self):
        self.install_stubs()
        result = create_team(self.store, self.value, "Trio", "new")
        observed = []

        async def automatic(panes):
            for pane in panes:
                definition = pane.definition
                observed.append(definition["title"])
                member = next(m for m in result["members"] if m["name"] == definition["title"])
                output = Path(definition["cwd"]) / member["destination"]
                self.assertTrue(output.read_text(encoding="utf-8").endswith(member["text"]))
            self.assertEqual("Trio", self.store.snapshot()["activeTeam"])

        async def serve(app):
            async with lifespan(app):
                await asyncio.sleep(0)

        with (patch.dict(os.environ, {"TERMGRID_INSTANCE_CONFIG": result["path"]}),
              patch.dict(os.environ, {"DTU_CHAT_ENDPOINT": "{}"}),
              patch("backend.picker.prepare", return_value=(
                  {"AICHAT_PORT": "8338", "DTU_CHAT_TEAM": "Trio"}, {"pid": 1234},
              )),
              patch.multiple(service, INSTALL_ROOT=self.root, STATIC_ROOT=ROOT / "static"),
              patch.object(service, "claim_port") as port, patch("uvicorn.Server") as server,
              patch.object(app_factory, "start_automatic", side_effect=automatic)):
            port.return_value.__enter__.return_value.getsockname.return_value = ("127.0.0.1", 8792)
            server.return_value.run.side_effect = lambda **_: asyncio.run(serve(server.call_args.args[0].app))
            service.main()
        self.assertEqual(observed, ["Codex", "Claude", "Agy"])
        state = self.store.activation()
        self.assertEqual(state["activeTeams"], [])
        self.assertFalse(state["recoveryRequired"])
        self.assertFalse(self.store.owner.exists())

    def test_edited_profile_never_runs_or_gets_replaced(self):
        result = create_team(self.store, self.value, "Trio", "new")
        path = Path(result["path"])
        path.write_text("// operator edit", encoding="utf-8")
        with patch("backend.control.start") as start, self.assertRaisesRegex(TeamConflict, "externally changed"):
            preflight_team(self.store, "Trio")
        start.assert_not_called()
        self.assertEqual(path.read_text(encoding="utf-8"), "// operator edit")

    def test_create_blocks_assigned_agent_before_writing(self):
        result = create_team(self.store, self.value, "Trio", "new")
        self.value["teams"]["Second"] = {"members": {"Codex": {"jobTitle": "Reviewer"}}}
        with self.assertRaisesRegex(ValueError, "Codex.*Trio.*Second"):
            create_team(self.store, self.value, "Second", result["revision"])
        self.assertFalse((self.store.profile_folder("Second")).exists())
        self.assertIn("Architect", Path(result["path"]).with_name("member-1.md").read_text(encoding="utf-8"))
        self.assertFalse(self.workspace.exists())
