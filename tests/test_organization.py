import random
from datetime import UTC, datetime
from unittest import TestCase

from backend.organization import Organization, TeamConflict
from backend.team_config import generation_for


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

    def test_seeded_roster_and_availability_sequences(self):
        rng = random.Random(37901)
        now = datetime(2026, 1, 1, tzinfo=UTC)
        for _ in range(100):
            owners = {f"Member{i}": f"Team{i % 3}" for i in range(9)}
            org = Organization({
                "agents": {name: {"ai": "codex"} for name in owners},
                "teams": {team: {"members": {n: {"jobTitle": "Peer"} for n, t in owners.items() if t == team}}
                          for team in sorted(set(owners.values()))},
            })
            away = set()
            for _ in range(20):
                name = rng.choice(list(owners))
                team = owners[name]
                if len(owners) > 1 and rng.randrange(4) == 0:
                    archive, _ = org.retire(name, now)
                    del owners[name]
                    away.discard(name)
                    self.assertEqual("retired", org.agents[archive]["status"])
                    self.assertIsNone(org.owner(name))
                    self.assertEqual("archivedTeam" in org.agents[archive], team not in owners.values())
                else:
                    away.symmetric_difference_update([name])
                    org.agents[name]["status"] = "on_leave" if name in away else "active"
                self.assertEqual(set(org.teams), set(owners.values()))
                actual = [(n, t) for t, data in org.teams.items() for n in data["members"]]
                self.assertCountEqual(actual, owners.items())
                active = rng.choice(sorted(org.teams))
                for member, owner in owners.items():
                    generation = generation_for(org.agents, member)
                    if member in away or owner != active:
                        with self.assertRaises(TeamConflict):
                            org.check_available(member, generation, active, active)
                    else:
                        org.check_available(member, generation, active, active)
