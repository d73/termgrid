"""Provider settings are hints only. Unrelated config never goes to the browser."""

import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.team_defaults import provider_defaults
from tests._test_paths import TEMP


class TeamDefaultsTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir=TEMP)
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)

    def write(self, name, data):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")

    def test_selected_models_only(self):
        self.write(".codex/config.toml", """
model = "base"
profile = "work"
model_reasoning_effort = "medium"
[profiles.work]
model = "custom"
[other]
token = "private"
""")
        self.write(".claude/settings.json", {
            "model": "sonnet", "effortLevel": "low",
            "modelSettings": {"sonnet": {"effortLevel": "high"}}, "env": {"OTHER": "private"},
        })
        self.write(".gemini/antigravity-cli/settings.json", {"model": "Gemini 4 Hydrogen (Medium)"})
        self.assertEqual(provider_defaults(self.home), {
            "codex": {"model": "custom", "effort": "medium"},
            "claude": {"model": "sonnet", "effort": "high"},
            "agy": {"model": "Gemini 4 Hydrogen", "effort": "medium"},
        })

    def test_bad_or_missing_settings_are_isolated_and_refreshable(self):
        self.write(".codex/config.toml", "invalid!")
        self.write(".claude/settings.json", {"model": [], "modelSettings": [], "effortLevel": "unknown"})
        self.assertEqual(provider_defaults(self.home), {"codex": {}, "claude": {}, "agy": {}})
        self.write(".claude/settings.json", {"model": "haiku", "effortLevel": "low"})
        self.assertEqual(provider_defaults(self.home)["claude"], {"model": "haiku", "effort": "low"})

    def test_generated_catalog_remembers_acp_without_cli(self):
        from backend.team_catalog import acp_models, discover, remember_acp

        models = acp_models({
            "sessionId": "private",
            "models": {"availableModels": [{"modelId": "one"}]},
            "configOptions": [
                {"id": "model", "options": [{"value": "one"}, {"options": [{"value": "two"}]}]},
                {"id": "effort", "options": [{"value": "private"}]},
            ],
        })
        remember_acp(self.home, "example", models)
        remember_acp(self.home, "example", ["two", "three"])
        remember_acp(self.home, "example", [])
        self.write(".codex/models_cache.json", {"models": [
            {"slug": "visible", "visibility": "list"}, {"slug": "private", "visibility": "hide"},
        ]})
        result = discover(self.home, {"example": False, "codex": True, "missing": False}, home=self.home)
        self.assertEqual(result["catalog"], {
            "example": {"acp": True, "models": ["one", "two", "three"]},
            "codex": {"acp": False, "models": ["visible"]},
        })
        self.assertEqual(json.loads((self.home / "config/team-providers.jsonc").read_text()), result["catalog"])

    def test_usage_discovery_merges_with_acp_and_survives_partial_refresh(self):
        from backend.team_catalog import discover, remember_acp

        path = self.home / "aiChat/usage-models.sqlite3"
        path.parent.mkdir()
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE models(provider TEXT, model TEXT)")
            db.executemany("INSERT INTO models VALUES (?, ?)", [
                ("codex", "shared"), ("codex", "new"), ("agy", "gemini-new"), ("agy", "other"),
            ])
        remember_acp(self.home, "codex", ["original", "shared"])
        status = discover(self.home, {"codex": True, "agy": False}, home=self.home)
        self.assertEqual(status["catalog"]["agy"], {"acp": False, "models": ["gemini-new"]})
        path.write_bytes(b"unreadable")
        self.write(".codex/models_cache.json", {"models": [{"slug": "latest", "visibility": "list"}]})
        status = discover(self.home, {"codex": True}, home=self.home)
        self.assertEqual(status["catalog"]["codex"]["models"], ["original", "shared", "new", "latest"])

    def test_idle_acp_config_updates_are_collected_together(self):
        from backend.agent_runtime.adapters import ACP
        from backend.team_catalog import acp_models

        adapter = ACP(None, None)
        adapter.session = "session"
        for model in ("one", "two"):
            adapter.notification("session/update", {"sessionId": "session", "update": {
                "sessionUpdate": "config_option_update",
                "configOptions": [{"category": "model", "currentValue": model}],
            }})
        self.assertEqual([acp_models(reply) for reply in adapter.catalog_replies], [["one"], ["two"]])

    def test_agy_only_offers_gemini_from_acp_cli_and_defaults(self):
        from unittest.mock import patch

        from backend.team_catalog import discover, remember_acp

        self.write(".gemini/antigravity-cli/settings.json", {"model": "claude-example"})
        remember_acp(self.home, "agy", ["claude-example", "Gemini Example"])
        path = self.home / "config/team-providers.jsonc"
        self.assertEqual(json.loads(path.read_text())["agy"]["models"], ["Gemini Example"])
        with patch("backend.team_catalog._agy_models", return_value=["gemini-test", "other"]):
            status = discover(self.home, {"agy": True}, refresh=True, home=self.home)
        self.assertEqual(status["catalog"]["agy"]["models"], ["Gemini Example", "gemini-test"])
