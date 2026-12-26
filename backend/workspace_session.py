"""One DTU window owns a long-lived Builder and at most one mounted team."""

import asyncio
import secrets
from contextlib import AsyncExitStack, ExitStack

from backend.app_factory import layout_session
from backend.app_state import AppState
from backend.lifecycle import Phase
from backend.team_store import TeamConflict
from backend.tickets import Tickets


class WorkspaceSession:
    def __init__(self, app, endpoint, resources):
        self.app = app
        self.home = app.state.termgrid
        self.endpoint = endpoint
        self.resources = resources
        self.team = None
        self.busy = False
        self.pending = None
        self.deployment = None
        self.failed_stop = False

    def reserve(self, state):
        if self.failed_stop:
            raise TeamConflict("Shutdown could not be verified. Close this workspace before retrying.")
        if self.busy or state is not self.app.state.termgrid or state.restarting:
            raise TeamConflict("Team changed. Refresh Team Builder.")
        if state is self.home and state.panes:
            raise TeamConflict("Close Builder terminals before starting a team.")
        self.busy = True

    async def start(self, target):
        state = AppState(workspace=self, restart_clients=self.home.restart_clients)
        async with AsyncExitStack() as stack:
            ownership = ExitStack()
            stack.push_async_callback(asyncio.to_thread, ownership.close)
            resources = self.resources(target, self.endpoint, ownership, state,
                                       managed=True, shutdown=self.home.shutdown)
            # Profile locks, aiChat readiness and startup hooks can block for seconds.
            await asyncio.to_thread(ownership.enter_context, resources)
            await stack.enter_async_context(layout_session(state, parent=self.home))
            self.team = stack.pop_all()
            self.app.state.termgrid = state

    async def stop(self):
        if not self.team:
            return
        # Pane shutdown and exit verification precede lease and profile release.
        try:
            await self.team.aclose()
        except Exception as exc:
            self.failed_stop = True
            self.home.notice = f"Team shutdown could not be verified. Reopen DTU. {exc}"
            raise TeamConflict(self.home.notice) from exc
        finally:
            self.team = None
            self.home.token = secrets.token_urlsafe(32)
            self.home.tickets = Tickets()
            self.app.state.termgrid = self.home

    async def change(self, target):
        # A disconnected HTTP caller must not abandon half-acquired resources.
        self.pending = asyncio.create_task(self._change(target))
        return await asyncio.shield(self.pending)

    async def _change(self, target):
        try:
            try:
                await self.stop()
            except TeamConflict:
                if self.deployment:
                    self.deployment.error = self.home.notice
                return {"disconnecting": False, "refreshWorkspaces": True}
            self.home.notice = ""
            if target is not None:
                try:
                    if self.deployment:
                        self.deployment.checking_profile()
                    await self.start(target)
                    if self.deployment:
                        self.deployment.index = len(self.deployment.steps)
                except (OSError, ValueError, RuntimeError) as exc:
                    self.home.notice = f"Could not start the team. {exc}"
                    if self.deployment:
                        self.deployment.error = self.home.notice
            return {"disconnecting": False, "refreshWorkspaces": True}
        finally:
            self.busy = False

    async def close(self):
        if self.pending and not self.pending.done():
            await self.pending
        if self.team:
            state = self.app.state.termgrid
            await self.stop()
            if state.lifecycle.phase is Phase.DISCONNECTED:
                target = state.lifecycle.next_layout()
                if target is not None:
                    self.home.lifecycle.disconnect(self.home, target)
