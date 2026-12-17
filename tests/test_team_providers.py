import unittest

from backend.team_providers import PROVIDERS, TEMPLATES


class ProviderTests(unittest.TestCase):
    def test_recipe_round_trip_for_every_template_and_effort(self):
        for kind, provider in TEMPLATES.items():
            for effort in (None, *provider.efforts):
                with self.subTest(template=kind, effort=effort):
                    agent = {"ai": provider.cli, "model": "sample"}
                    if effort:
                        agent["effort"] = effort
                    recipe = provider.recipe(agent, kind)
                    self.assertEqual(recipe["template_type"], kind)
                    stock = ["--", "one", "two", "three", "four"] if kind in provider.stock_templates else []
                    command = stock + recipe["argsAppend"]
                    pane = {"command": command, "title": "Writer"}
                    self.assertEqual(provider.import_settings(pane, kind), agent)
                    provider.validate_options("Writer", agent, command[1:])

    def test_import_rejects_foreign_flags_and_launch_rejects_duplicates(self):
        codex = PROVIDERS["codex"]
        with self.assertRaisesRegex(ValueError, "unsupported argsAppend"):
            codex.import_settings({"title": "Lead", "command": ["--", "--effort", "high"]}, "codex_wrapper")
        with self.assertRaisesRegex(ValueError, "Stale effort"):
            codex.validate_options("Lead", {"effort": "high"}, codex.effort_arguments("high") * 2)
