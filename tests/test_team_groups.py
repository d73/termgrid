"""Subgroups share reporting targets, never pane identities."""

from unittest import TestCase

from backend.organization import Organization
from backend.team_config import directory_document
from backend.team_instructions import InstructionGenerator
from tests._test_paths import TEMP


class SubgroupTests(TestCase):
    def setUp(self):
        self.groups = {"Engineering": {}, "Quality": {"reportsTo": "Engineering"}}
        self.members = {name: {"jobTitle": "Developer", "instructionSource": "generated",
                               "reportsTo": "Engineering" if name in ("Nova", "Atlas") else "Quality"}
                        for name in ("Nova", "Atlas", "Iris", "Finn")}
        self.directory = {"version": 1, "agents": {name: {"ai": "codex"} for name in self.members},
                          "teams": {"Product": {"members": self.members, "groups": self.groups}}}

    def test_shared_instructions_and_leave(self):
        directory_document(TEMP / "config/teams.jsonc", self.directory)
        self.directory["agents"]["Nova"]["status"] = "on_leave"
        generator = InstructionGenerator(self.directory, "Product")
        self.assertIn("Reports to Engineering (Nova, Atlas).", generator.render("Iris"))
        self.assertIn("Direct reports: Iris, Finn.", generator.render("Atlas"))
        self.assertIn("Engineering (Atlas)", generator.render("Iris", launch=True))
        self.assertNotIn("Nova", generator.render("Iris", launch=True))
        self.directory["agents"]["Atlas"]["status"] = "on_leave"
        generator = InstructionGenerator(self.directory, "Product")
        self.assertIn("Reports to the human manager.", generator.render("Iris", launch=True))

    def test_invalid_graphs(self):
        for parent in ("Iris", "Quality", "Missing"):
            self.groups["Engineering"]["reportsTo"] = parent
            with self.subTest(parent=parent), self.assertRaisesRegex(ValueError, "cycle|must be in this team"):
                directory_document(TEMP / "config/teams.jsonc", self.directory)
        self.groups["Engineering"] = {}
        self.groups["ATLAS"] = {}
        with self.assertRaisesRegex(ValueError, "distinct"):
            directory_document(TEMP / "config/teams.jsonc", self.directory)

    def test_removing_group_manager_detaches_group(self):
        self.groups["Quality"]["reportsTo"] = "Nova"
        team = Organization(self.directory).team("Product")
        self.assertEqual(["Quality"], team.remove_member("Nova"))
        self.assertIsNone(self.groups["Quality"]["reportsTo"])
        self.assertEqual("Quality", self.members["Finn"]["reportsTo"])
