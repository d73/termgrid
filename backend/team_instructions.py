"""Render approved team documents and temporary launch instructions from one source."""

import re

from backend.organization import Organization

LEAD_TEXT = "Coordinate requests, assign work, review results and report completion to the human manager."


def worker_text(role, team, manager):
    return (f"Carry out the work of the {role} on {team}. Confirm scope, report blockers and hand off results "
            f"to {manager or 'the human manager'}.")


class InstructionGenerator:
    def __init__(self, directory, name):
        self.team = Organization(directory).team(name)
        self.members = self.team.members
        self.available = {n: self.members[n] | {"reportsTo": self.team.available_manager(n)}
                          for n in self.team.active_members()}

    def default(self, name, members):
        role = members[name]
        manager = role.get("reportsTo")
        if not manager and any(r.get("reportsTo") == name for r in members.values()):
            return LEAD_TEXT
        return worker_text(role["jobTitle"], self.team.name, manager)

    def generated(self, name):
        role = self.members[name]
        if "instructionSource" in role:
            return role["instructionSource"] == "generated"
        # Only older documents need the exact original template comparison.
        return role.get("instructions") == self.default(name, self.members)

    def responsibilities(self, name, *, launch=False):
        if self.generated(name):
            return self.default(name, self.available if launch else self.members)
        return self.members[name].get("instructions", "")

    def render(self, name, *, launch=False):
        members = self.available if launch else self.members
        role = members[name]
        reports = [n for n, m in members.items() if m.get("reportsTo") == name]
        lines = [f"# {name} · {role['jobTitle']}", f"Reports to {role.get('reportsTo') or 'the human manager'}.",
                 "Direct reports: " + (", ".join(reports) or "none") + "."]
        if self.team.data.get("includeRoster"):
            lines.extend(["", "## Current team", ""])
            for colleague, entry in members.items():
                manager = entry.get("reportsTo") or "the human manager"
                lines.append(f"- {colleague} · {entry['jobTitle']} · reports to {manager}")
        for title, content in (("Responsibilities", self.responsibilities(name, launch=launch)),
                               ("Team agreement", self.team.data.get("agreement"))):
            if content:
                lines.extend(["", "## " + title, "", content])
        return "\n".join(lines) + "\n"

    def generated_sections(self):
        return {name: self.responsibilities(name) for name in self.members if self.generated(name)}

    def refresh_after_retirement(self, team, retiring):
        """Use the pre-retirement roster to recognize legacy templates before reporting changes."""
        mention = re.compile(rf"(?<![\w-]){re.escape(retiring)}(?![\w-])", re.IGNORECASE)
        review = ["Team agreement"] if mention.search(team.get("agreement", "")) else []
        for member, role in team["members"].items():
            if self.generated(member):
                role.pop("instructions", None)
                role["instructionSource"] = "generated"
            elif mention.search(role.get("instructions", "")):
                review.append(member)
        return review
