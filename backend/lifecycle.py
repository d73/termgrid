"""One layout lifetime, from startup to a verified disconnection."""

import json
from enum import Enum, auto
from hashlib import sha256

from backend.panes import process_running


class Phase(Enum):
    STARTING = auto()
    RUNNING = auto()
    DISCONNECTING = auto()
    DISCONNECTED = auto()


class ApplicationLifecycle:
    def __init__(self):
        self.phase = Phase.STARTING
        self._target = None

    def started(self):
        if self.phase is not Phase.STARTING:
            raise RuntimeError("Layout already started")
        self.phase = Phase.RUNNING

    def disconnect(self, state, target=None):
        if self.phase is not Phase.RUNNING or not state.shutdown:
            raise RuntimeError("This layout is not available for shutdown.")
        self._target = target
        self.freeze(state)
        state.shutdown()

    def freeze(self, state):
        self.phase = Phase.DISCONNECTING
        for pane in state.panes.values():
            pane.lifecycle.begin_team_shutdown()

    def verify_exit(self, panes):
        if self.phase is not Phase.DISCONNECTING or any(process_running(p.process) for p in panes):
            raise RuntimeError("Could not verify that all terminals disconnected.")
        self.phase = Phase.DISCONNECTED

    def next_layout(self):
        if self._target is not None and self.phase is not Phase.DISCONNECTED:
            raise RuntimeError("Could not verify that all terminals disconnected. Team switch cancelled.")
        return self._target


def session_review(state):
    sessions = []
    for pane in state.panes.values():
        sessions.append((pane.definition["id"], pane.definition["title"], pane.session_generation,
                         pane.status, pane.action_gate.locked()))
    revision = sha256(json.dumps([state.instance_id, sessions]).encode()).hexdigest()
    return {"revision": revision, "panes": [{"name": name, "status": "busy" if busy else status}
                                            for _, name, _, status, busy in sessions]}
