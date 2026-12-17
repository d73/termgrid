"""Bind only a digest through the wrapper. Send evidence directly to the room."""

import asyncio
import hashlib
import secrets

from backend.quota_pause import PAUSED, RECOVERED, QuotaEndpoint


class ManagedQuota(QuotaEndpoint):
    def __init__(self, port, identity, generation):
        super().__init__(f"http://127.0.0.1:{int(port)}", agent=identity, generation=generation)
        self._token = secrets.token_hex(32)
        self.binding = {
            "identity": identity,
            "generation": generation,
            "digest": hashlib.sha256(self._token.encode()).hexdigest(),
        }
        self.latest = None
        self.pending_recovery = None
        self.delivery = None
        self.changed = asyncio.Event()

    def observe(self, name, value, session):
        if name == "incident" and value in ("quota", "spend_limit"):
            state = {"state": PAUSED, "reason": value}
        elif name == "end" and value == "completed" and session.outcome == "completed":
            state = {"state": RECOVERED}
        else:
            return
        if self.latest and self.latest[1] == state:
            return
        self.latest = (session.revision, state)
        # A later pause must start a new grace period in aiChat. Keep the
        # intervening recovery until acknowledged, even across retry delays.
        if state["state"] == RECOVERED:
            self.pending_recovery = self.latest
        self.changed.set()
        if self.delivery is None or self.delivery.done():
            self.delivery = asyncio.create_task(self._deliver())

    async def _deliver(self):
        while self.latest:
            self.changed.clear()
            report = self.pending_recovery or self.latest
            seq, state = report
            result = await asyncio.to_thread(self._post, self._token, seq, state)
            acknowledged = result in ("accepted", "duplicate")
            if acknowledged and report is self.pending_recovery:
                self.pending_recovery = None
                if report is self.latest:
                    return
                continue
            if self.changed.is_set():
                continue
            if result in ("stale", "invalid"):
                return
            # Replay pauses to reconcile a restarted aiChat server. A first
            # report can precede the wrapper's authenticated heartbeat.
            try:
                await asyncio.wait_for(self.changed.wait(), 10 if acknowledged else 2)
            except TimeoutError:
                pass

    async def close(self):
        if self.delivery:
            self.delivery.cancel()
            await asyncio.gather(self.delivery, return_exceptions=True)
        self._token = None
