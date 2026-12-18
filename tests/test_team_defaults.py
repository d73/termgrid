"""Provider settings are hints only. Unrelated config never goes to the browser."""

import json
import unittest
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
