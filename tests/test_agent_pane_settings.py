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
