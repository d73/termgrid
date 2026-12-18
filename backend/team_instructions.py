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
        self.members = self.reporting(self.team.members)
        self.available = self.reporting(self.team.active_members())

    def reporting(self, roster):
        result = {}
        for name in roster:
            role = self.team.members[name]
            target, recipients = self.team.reporting_target(name, roster)
            group = role.get("reportsTo")
            result[name] = role | {"reportsTo": target, "recipients": recipients,
                                   "group": group if group in self.team.data.get("groups", {}) else None}
        return result

    def default(self, name, members):
        role = members[name]
        manager = role.get("reportsTo")
        if not manager and any(name in r["recipients"] for r in members.values()):
            return LEAD_TEXT
        return worker_text(role["jobTitle"], self.team.name, manager)

    def generated(self, name):
        return self.members[name].get("instructionSource") == "generated"

    def responsibilities(self, name, *, launch=False):
        if self.generated(name):
            return self.default(name, self.available if launch else self.members)
        return self.members[name].get("instructions", "")

    def render(self, name, *, launch=False):
        members = self.available if launch else self.members
        role = members[name]
        reports = [n for n, m in members.items() if name in m["recipients"]]
        lines = [f"# {name} · {role['jobTitle']}", f"Reports to {role.get('reportsTo') or 'the human manager'}.",
                 "Direct reports: " + (", ".join(reports) or "none") + "."]
        if role["group"]:
            lines.insert(1, f"Subgroup: {role['group']}.")
        lines.extend(["", "## Current team", ""])
        for colleague, entry in members.items():
            manager = entry.get("reportsTo") or "the human manager"
            group = f" · {entry['group']}" if entry["group"] else ""
            lines.append(f"- {colleague} · {entry['jobTitle']}{group} · reports to {manager}")
        for title, content in (("Responsibilities", self.responsibilities(name, launch=launch)),
                               ("Team agreement", self.team.data.get("agreement"))):
            if content:
                lines.extend(["", "## " + title, "", content])
        return "\n".join(lines) + "\n"

    def generated_sections(self):
        return {name: self.responsibilities(name) for name in self.members if self.generated(name)}

    @staticmethod
    def retirement_mentions(team, retiring):
        mention = re.compile(rf"(?<![\w-]){re.escape(retiring)}(?![\w-])", re.IGNORECASE)
        review = ["Team agreement"] if mention.search(team.get("agreement", "")) else []
        for member, role in team["members"].items():
            if mention.search(role.get("instructions", "")):
                review.append(member)
        return review
