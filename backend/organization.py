"""Business rules over validated team documents. No filesystem or server dependencies."""

from dataclasses import dataclass

from backend.team_config import generation_for, name_key


class TeamConflict(RuntimeError):
    pass


@dataclass(frozen=True)
class Agent:
    name: str
    settings: dict

    @property
    def active(self):
        return self.settings.get("status", "active") == "active"

    def archive(self, now):
        if self.settings.get("status") == "retired":
            raise TeamConflict("An archived agent cannot retire again.")
        return self.settings | {"originalName": self.name, "retiredAt": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                "status": "retired"}


class Team:
    def __init__(self, name, data, agents):
        self.name = name
        self.data = data
        self.members = data["members"]
        self.agents = agents

    def active_members(self):
        return [name for name in self.members if Agent(name, self.agents[name]).active]

    def launch_roster(self):
        if not self.members:
            raise TeamConflict("Add a member to this team before launching.")
        members = self.active_members()
        if not members:
            raise TeamConflict("All members are on leave. Return a member before launching.")
        return members

    def reporting_target(self, member, roster):
        """Members share the reporting line of their immediate group."""
        groups = self.data.get("groups", {})
        parent = self.members[member].get("reportsTo")
        if parent in groups:
            parent = groups[parent].get("reportsTo")
        # Skip unavailable managers and groups without available direct members.
        while parent:
            if parent in groups:
                recipients = [n for n in roster if self.members[n].get("reportsTo") == parent]
                if recipients:
                    return f"{parent} ({', '.join(recipients)})", recipients
                parent = groups[parent].get("reportsTo")
            elif parent in roster:
                return parent, [parent]
            else:
                parent = self.members[parent].get("reportsTo")
        return None, []

    def available_manager(self, member):
        return self.reporting_target(member, self.active_members())[0]

    def remove_member(self, name):
        team = self.data
        order = list(team.get("order", team["members"]))
        ids = team.setdefault("paneIds", {member: f"member-{i}" for i, member in enumerate(order, 1)})
        slot = ids.pop(name)
        team["members"].pop(name)
        team["order"] = [n for n in order if n != name]
        team.get("positions", {}).pop(name, None)
        reports = []
        for group_name, group in team.get("groups", {}).items():
            if group.get("reportsTo") == name:
                group["reportsTo"] = None
                reports.append(group_name)
        for member, role in team["members"].items():
            if role.get("reportsTo") == name:
                role["reportsTo"] = None
                reports.append(member)
        if "imported" in team:
            imported = team["imported"]
            binding = imported["panes"].pop(slot, None)
            if binding:
                for pane in imported["panes"].values():
                    pane["readyAfter"] = [n for n in pane["readyAfter"] if n != binding["id"]]
                for space in imported["workspaces"]:
                    if space.get("maximized") == binding["id"]:
                        space["maximized"] = None
        return reports


class Organization:
    def __init__(self, directory):
        self.directory = directory
        self.agents = directory["agents"]
        self.teams = directory["teams"]

    def team(self, name):
        return Team(name, self.teams[name], self.agents)

    def owner(self, name):
        return next((team for team, data in self.teams.items() if name in data["members"]), None)

    def retire(self, name, now, *, approved_text=None):
        record = Agent(name, self.agents[name]).archive(now)
        archive = self._archive_name(name, now)
        owner = self.owner(name)
        reports = []
        if owner:
            team = self.team(owner)
            record.update(lastTeam=owner, lastTitle=team.members[name]["jobTitle"], approvedText=approved_text)
            if len(team.members) == 1:
                record["archivedTeam"] = self.teams.pop(owner)
                links = []
                for project in self.directory.get("projects", []):
                    if owner in project["teams"]:
                        links.append({"name": project["name"], "path": project["path"]})
                        project["teams"].remove(owner)
                if links:
                    record["archivedProjects"] = links
                    self.directory["projects"] = [p for p in self.directory["projects"] if p["teams"]]
            else:
                reports = team.remove_member(name)
        del self.agents[name]
        self.agents[archive] = record
        return archive, reports

    def check_available(self, name, generation, team, active):
        if team is not None and (not active or name_key(team) != name_key(active)):
            raise TeamConflict("This team is no longer active.")
        if team is not None and name not in self.teams.get(active, {}).get("members", {}):
            raise TeamConflict("This agent is no longer a member of the active team.")
        if active and team is None:
            members = self.teams.get(active, {}).get("members", {})
            if any(name_key(member) == name_key(name) for member in members):
                raise TeamConflict(f"{name} belongs to running team {active}. Stop that team first.")
        if generation != generation_for(self.agents, name):
            raise TeamConflict(f"{name} has a retired workspace. Launch the current managed team instead.")
        for registered, settings in self.agents.items():
            if name_key(registered) == name_key(name) and not Agent(registered, settings).active:
                raise TeamConflict(f"{registered} is unavailable. Check the Teams roster before starting this pane.")

    def _archive_name(self, name, now):
        stem = f"{name}.deleted.{now:%Y%m%dT%H%M%SZ}"
        taken = {name_key(n) for n in self.agents}
        key = stem
        suffix = 1
        while name_key(key) in taken:
            key = f"{stem}-{suffix}"
            suffix += 1
        return key

    def check_change(self, after, activation, *, retirement=None, projects=False, renames=None):
        if renames is None:
            renames = {}
        if not isinstance(renames, dict) or not all(isinstance(v, str) for v in renames.values()):
            raise TeamConflict("Invalid agent renames.")
        if len(set(renames.values())) != len(renames):
            raise TeamConflict("Choose distinct names for renamed agents.")
        for source, target in renames.items():
            owner = self.owner(source)
            if (owner is None or source in after["agents"] or target in self.agents
                    or target not in after["teams"].get(owner, {}).get("members", {})):
                raise TeamConflict("Rename a saved member to an unused name on the same team.")
        before = self.directory
        removed = before["teams"].keys() - after["teams"].keys()
        if removed:
            owner = self.owner(retirement[0]) if retirement else None
            if (retirement is None or owner is None or removed != {owner} or len(self.teams[owner]["members"]) != 1
                    or after["agents"].get(retirement[1], {}).get("archivedTeam") != self.teams[owner]):
                raise TeamConflict("Only retiring the last agent can archive a team.")
        if not projects and not removed and before.get("projects", []) != after.get("projects", []):
            raise TeamConflict("Use Projects to change folder links.")
        if activation["recoveryRequired"]:
            raise TeamConflict("Verify the previous team shutdown before editing the directory.")
        retiring, archive = retirement or (None, None)
        if retirement:
            original = before["agents"].get(retiring)
            record = after["agents"].get(archive, {})
            if (not original or original.get("status") == "retired" or retiring in after["agents"]
                    or archive in before["agents"] or record.get("status") != "retired"
                    or record.get("originalName") != retiring):
                raise TeamConflict("Invalid retirement. Reopen the directory.")
        for active in activation.get("activeTeams", [activation["activeTeam"]]):
            if active not in before["teams"]:
                continue
            previous = before["teams"][active]["members"]
            remaining = after["teams"].get(active, {}).get("members", {})
            if any(n not in remaining or before["agents"][n].get("status", "active")
                   != after["agents"][n].get("status", "active") for n in previous):
                raise TeamConflict(f"Stop {active!r} before removing members or changing employment status.")
        for team, roster in after["teams"].items():
            previous = before["teams"].get(team, {})
            if roster.get("profileId") != previous.get("profileId"):
                raise TeamConflict("Cannot change the team profile ID.")
            previous_members = previous.get("members", {})
            for name in roster["members"]:
                if name in before["agents"] and name not in previous_members:
                    raise TeamConflict(f"{name!r} is already registered. Choose a new name for {team!r}.")
        for name, agent in before["agents"].items():
            if name not in after["agents"] and name != retiring and name not in renames:
                raise TeamConflict(f"Removing a membership must retain {name!r} in the directory.")
            if agent.get("status") == "retired" and agent != after["agents"][name]:
                raise TeamConflict(f"Cannot restore or edit retired agent {name!r}.")
        for name, agent in after["agents"].items():
            previous = before["agents"].get(name, {})
            if name != archive and agent.get("status") == "retired" and previous.get("status") != "retired":
                raise TeamConflict("Retirement requires a separate archive operation.")
