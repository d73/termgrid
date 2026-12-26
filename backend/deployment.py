"""Read-only deployment status for the persistent DTU workspace."""

from backend.panes import starts_automatically
from backend.web_workspace import BUILDER_URL, CHAT_URL


def plan(config, room, outgoing):
    steps = [{"label": "Check team and project"}]
    if outgoing:
        steps.append({"label": f"Stop {outgoing}"})
    steps.append({"label": "Check profile availability", "stage": "profile"})
    spaces = config.workspaces
    chat = next((s["name"] for s in spaces if s.get("url") == CHAT_URL), None)
    if chat and chat.casefold() != "aichat":
        room = chat
    steps.append({"label": f"Connect to {room or 'team chat'}"})
    steps.append({"label": "Prepare team and instructions"})
    automatic = {p["id"]: p["title"] for p in config.panes if starts_automatically(p)}
    for space in spaces:
        if space.get("url") in (CHAT_URL, BUILDER_URL):
            continue
        panes = {k: automatic[k] for k in space.get("layout", {}) if k in automatic}
        steps.append({"label": f"Start {space['name']} workspace", "panes": panes})
    return steps


class Deployment:
    def __init__(self, steps, instance):
        self.instance = instance
        self.steps = steps
        self.index = 1
        self.error = ""

    def checking_profile(self):
        self.index = next(i for i, step in enumerate(self.steps) if step.get("stage") == "profile")

    def snapshot(self, state):
        index = self.index
        rows = []
        for i, step in enumerate(self.steps):
            status = "Done" if i < index else "Pending"
            details = []
            if i == index:
                status = "Failed" if self.error else "Running"
            if "panes" in step and index == len(self.steps):
                for key, title in step["panes"].items():
                    pane = state.panes.get(key)
                    phase = pane.status if pane else "missing"
                    details.append(f"{title} · {phase}")
                    if phase not in ("running", "starting"):
                        status = "Failed"
                    elif phase == "starting" and status != "Failed":
                        status = "Running"
            rows.append(dict(status=status, details=details))
        return {"instance": self.instance, "rows": rows, "error": self.error}
