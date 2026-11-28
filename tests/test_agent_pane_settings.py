import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi import HTTPException

from backend import service
from backend.instance_config import apply_instance_config
from backend.panes import Pane, starts_automatically
from tests._test_paths import TEMP


class AgentPaneSettingsTests(unittest.TestCase):
    def test_create_agent_preserves_pane_title_and_registers_lowercase_identity(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            root = Path(directory)
            path = root / "panes.json"
            path.write_text("[]", encoding="utf-8")
            with patch.object(service, "DATA", root), patch.object(service, "PANES", {}):
                pane = asyncio.run(service.create_agent_pane({"role": "codex", "name": "ResearchOps-2"}))["pane"]
                self.assertEqual(pane["id"], "agent-researchops-2")
                self.assertEqual(pane["agentName"], "researchops-2")
                self.assertEqual(pane["displayName"], "ResearchOps-2")

                [saved] = service.load_panes()
                command = saved["command"]
                self.assertEqual(command[command.index("--name") + 1], "researchops-2")
                self.assertEqual(command[command.index("--label") + 1], "researchops-2")
                self.assertEqual(Pane(saved, None).snapshot()["displayName"], "ResearchOps-2")

                for name, expected_status in (("researchOPS-2", 409), ("SYSTEM", 400),
                                              ("Claude-2", 400), ("Kelvin", 400), ("-Title", 400)):
                    with self.subTest(name=name), self.assertRaises(HTTPException) as error:
                        asyncio.run(service.create_agent_pane({"role": "codex", "name": name}))
                    self.assertEqual(error.exception.status_code, expected_status)
                self.assertEqual(len(service.load_panes()), 1)

                updated = asyncio.run(service.update_agent_pane(
                    pane["id"], {"name": "researchops-2"}
                ))["pane"]
                self.assertIsNone(updated["displayName"])
                self.assertEqual(updated["agentName"], "researchops-2")

    def test_deleted_stopped_pane_is_removed_on_bootstrap(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            root = Path(directory)
            definition = {"id": "saved", "title": "Claude", "role": "claude", "cwd": str(root),
                          "command": ["claude.exe"]}
            saved = Pane(definition, None)
            deleted = Pane(definition | {"id": "deleted"}, None)
            running = Pane(definition | {"id": "running"}, None)
            running.status = "running"
            panes = {"saved": saved, "deleted": deleted, "running": running}
            path = root / "panes.json"
            with patch.object(service, "DATA", root), patch.object(service, "PANES", panes):
                path.write_text("[", encoding="utf-8")
                self.assertEqual(len(asyncio.run(service.bootstrap())["panes"]), 3)
                path.write_text(json.dumps([definition]), encoding="utf-8")
                bootstrap = asyncio.run(service.bootstrap())
                self.assertEqual([pane["id"] for pane in bootstrap["panes"]], ["saved", "running"])
                self.assertEqual(panes, {"saved": saved, "running": running})

                panes["deleted"] = deleted
                with self.assertRaises(HTTPException) as error:
                    asyncio.run(service.pane_action("deleted", "start"))
                self.assertEqual(error.exception.status_code, 404)
                self.assertNotIn("deleted", panes)

    def test_agent_edits_survive_reapplying_the_profile(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            root = Path(directory)
            wrapper_dir = root / "agentchattr"
            wrapper_dir.mkdir()
            target = root / "New working directory"
            config = root / "ai.json"
            definition = {
                "id": "c1", "title": "Codex", "role": "codex", "cwd": str(wrapper_dir),
                "command": ["python.exe", str(wrapper_dir / "wrapper.py"), "codex", "--name", "c1", "--", "--flag"],
                "autoStart": True,
            }
            config.write_text(json.dumps({"panes": [definition], "workspaces": []}), encoding="utf-8")
            legacy = {**definition, "agentOverrides": {"cwd": str(target), "autoStart": False}}
            (root / "panes.json").write_text(json.dumps([legacy]), encoding="utf-8")
            apply_instance_config(config, root, root)
            with patch.object(service, "DATA", root), patch.object(service, "PANES", {}):
                pane = Pane(service.load_panes()[0], None)
                pane.process = object()
                process = pane.process
                pane.status = "running"
                service.PANES["c1"] = pane
                options = {"name": " Release checks ", "cwd": str(target), "autoStart": True, "role": "claude"}
                updated = asyncio.run(service.update_agent_pane("c1", options))["pane"]
                self.assertEqual(updated["displayName"], "Release checks")
                self.assertEqual(updated["agentName"], "c1")
                self.assertEqual(updated["role"], "codex")
                self.assertEqual(updated["status"], "running")
                self.assertIs(pane.process, process)

                apply_instance_config(config, root, root)
                saved = service.load_panes()[0]
                self.assertEqual(saved["command"], definition["command"])
                self.assertEqual(saved["cwd"], str(wrapper_dir))
                self.assertEqual(saved["agentOverrides"], {"displayName": "Release checks", "autoStart": False})
                self.assertEqual(Pane(saved, None).snapshot()["agentConfig"], {"autoStart": False})
                self.assertFalse(starts_automatically(saved))

                reset = {"name": "c1"}
                self.assertIsNone(asyncio.run(service.update_agent_pane("c1", reset))["pane"]["displayName"])
                self.assertEqual(service.load_panes()[0]["agentOverrides"], {"autoStart": False})

            spawn = Mock(side_effect=RuntimeError("stop after recording the launch"))
            with patch("backend.winjob.Job"), patch("backend.winjob.Gate"):
                with self.assertRaisesRegex(RuntimeError, "recording the launch"):
                    Pane(legacy, None, spawn=spawn).start()
            self.assertEqual(spawn.call_args.kwargs["cwd"], str(wrapper_dir))
            self.assertEqual(spawn.call_args.args[0][-len(definition["command"]):], definition["command"])

    def test_invalid_edits_leave_direct_agent_settings_untouched(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            root = Path(directory)
            data = root / "panes.json"
            definition = {"id": "codex", "title": "Codex", "role": "codex", "cwd": str(root), "command": ["codex.exe"]}
            original = json.dumps([definition])
            data.write_text(original, encoding="utf-8")
            pane = Pane(definition, None)
            with patch.object(service, "DATA", root), patch.object(service, "PANES", {"codex": pane}):
                options = {"name": "Build"}
                for invalid in ({"name": "  "}, {"name": 1}):
                    with self.assertRaises(HTTPException) as error:
                        asyncio.run(service.update_agent_pane("codex", options | invalid))
                    self.assertEqual(error.exception.status_code, 400)
                    self.assertEqual(data.read_text(encoding="utf-8"), original)
                    self.assertIs(pane.definition, definition)
                asyncio.run(service.update_agent_pane("codex", options))
                self.assertEqual(pane.definition["cwd"], str(root))
                self.assertFalse(starts_automatically(pane.definition))
