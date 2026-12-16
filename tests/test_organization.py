from datetime import UTC, datetime
from unittest import TestCase

from backend.organization import Organization, TeamConflict


class OrganizationTests(TestCase):
    def setUp(self):
        members = {"Ada": {"jobTitle": "Lead"}, "Lee": {"jobTitle": "Manager", "reportsTo": "Ada"},
                   "Pat": {"jobTitle": "Reviewer", "reportsTo": "Lee"}}
        agents = {n: {"ai": "codex"} for n in members}
        self.org = Organization({"teams": {"Trio": {"members": members}}, "agents": agents})

    def test_temporary_reporting_skips_absent_managers(self):
        team = self.org.team("Trio")
        self.org.agents["Lee"]["status"] = "on_leave"
        self.assertEqual(team.launch_roster(), ["Ada", "Pat"])
        self.assertEqual(team.available_manager("Pat"), "Ada")
        self.org.agents["Ada"]["status"] = "on_leave"
        self.assertIsNone(team.available_manager("Pat"))
        self.assertEqual(team.members["Pat"]["reportsTo"], "Lee")

    def test_retirement_keeps_archive_and_detaches_reports(self):
        key, reports = self.org.retire("Lee", datetime.now(UTC), approved_text="Review patches")
        self.assertIsNone(self.org.owner("Lee"))
        self.assertEqual(self.org.agents[key]["approvedText"], "Review patches")
        self.assertEqual(reports, ["Pat"])
        self.assertIsNone(self.org.team("Trio").members["Pat"]["reportsTo"])
        with self.assertRaises(TeamConflict):
            self.org.retire(key, datetime.now(UTC))
