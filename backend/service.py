"""Service CLI and compatibility imports for existing callers."""

import asyncio
import json
import os
import re
import secrets
from contextlib import ExitStack

from backend import startup_hook
from backend.api.dependencies import ROOT, WEB, layout_runtime
from backend.api.pane_routes import create_pane, pane_action, update_pane
from backend.api.settings_routes import bootstrap, put_settings
from backend.api.startup import start_automatic
from backend.api.ws_routes import terminal_socket
from backend.app_factory import create_app, lifespan, presence_watch
from backend.app_state import AppState
from backend.bridge import PaneBridge
from backend.instance import Profile, control_files
from backend.instance_lock import InstanceLock, service_lock
from backend.layout_runtime import LayoutRuntime
from backend.pane_start import cleanup_completed_start, start_pane
from backend.panes import Pane, PaneError, wait_for_process_exit
from backend.path_migration import migrate_logs, open_runtime_log
from backend.paths import runtime_log_path, select_layout
from backend.ports import claim_port
from backend.startup_hook import reject_recursive_launch, run_startup_hook
from backend.state_io import write_text
from backend.team_activation import TeamLease, managed_team
from backend.team_sessions import empty_layout
from backend.terminal_session import guarded_terminal_write

app = create_app()


def main():
    reject_recursive_launch()
    with service_lock(ROOT), ExitStack() as resources:
        migrate_logs(ROOT)
        selected = LayoutRuntime(select_layout(ROOT, migrate=True), ROOT, allow_missing_workspaces=None)
        selected.project = json.loads(os.environ.pop("TERMGRID_PROJECT", "null"))
        endpoint = None
        notice = ""
        while selected is not None:
            # serve_layout returns only after shutdown, lease release and profile unlock.
            app = create_app()
            state = app.state.termgrid
            state.notice = notice
            try:
                selected, endpoint = serve_layout(selected, endpoint, resources, app)
                notice = ""
            except (OSError, ValueError, RuntimeError) as exc:
                # Recover only a failed incoming launch, never a failed disconnect.
                if endpoint is None or state.layout or state.panes or state.next_layout or not managed_team(ROOT, selected.path):
                    raise
                selected = empty_layout(ROOT)
                notice = f"Could not start the next team. {exc}"


def serve_layout(selected, endpoint, resources, app):
    import sys

    import uvicorn

    from backend.control import ServiceStartupEvents

    startup_events = ServiceStartupEvents()
    profile = Profile.for_launch(ROOT, selected.config)
    data = profile.data
    state = app.state.termgrid
    defaults = selected.config._defaults
    data.mkdir(parents=True, exist_ok=True)
    if not (WEB / "index.html").is_file():
        raise RuntimeError(f"Frontend not installed: {WEB / 'index.html'}")
    preferred = os.environ.pop("TERMGRID_RESTART_PORT", "")
    preferred = int(preferred) if re.fullmatch(r"[0-9]{1,5}", preferred) else None
    lock = InstanceLock(profile.lock, {"layoutPath": str(selected.path), "instanceId": state.instance_id})
    control_path = None
    team = TeamLease(ROOT)
    try:
        selected.check_disk()
        team.acquire(selected.config, project=selected.project)
        migrate_logs(ROOT, profile.name)
        if sys.stdout is None or sys.stderr is None:
            log_path = runtime_log_path(ROOT, "termgrid.log", profile.name)
            stream = open_runtime_log(log_path, encoding="utf-8", buffering=1)
            sys.stdout = sys.stderr = stream
        try:
            if selected.config.startup_cmd:
                startup_events.report('sync', 'started')
                try:
                    selected.check_disk()
                    run_startup_hook(selected.config, ROOT)
                    # The hook may provision workspace folders. Check the same layout again before spawning.
                    verified = LayoutRuntime(selected.path, ROOT)
                    selected.check_disk()
                    selected = verified
                except Exception as exc:
                    prefix = f'startup_cmd timed out after {startup_hook.HOOK_TIMEOUT:g} seconds ('
                    startup_events.report('sync', 'timeout' if str(exc).startswith(prefix) else 'failed')
                    raise
                startup_events.report('sync', 'passed')
            startup_events.report('service', 'started')
        finally:
            startup_events.close()
        for stale in control_files(data):
            stale.unlink(missing_ok=True)
        if endpoint is None:
            endpoint = resources.enter_context(claim_port(
                profile.name, selected.path, fixed=selected.config.port,
                minimum=defaults["min_port"], maximum=defaults["max_port"], preferred=preferred,
            ))
        state.port = endpoint.getsockname()[1]
        # Windows Proactor can fail to detach a reset socket. Keep the bounded Selector shutdown.
        server = uvicorn.Server(uvicorn.Config(
            app, host="127.0.0.1", port=state.port, proxy_headers=False, access_log=False,
            loop="asyncio:SelectorEventLoop" if os.name == "nt" else "auto",
            timeout_graceful_shutdown=5,
        ))

        def shut_down():
            server.should_exit = True

        state.shutdown = shut_down
        state.control_token = secrets.token_urlsafe(32)
        control_path = data / f".termgrid-control-{state.port}.json"
        write_text(control_path, json.dumps({"token": state.control_token, "layoutPath": str(selected.path),
                                             "instanceId": state.instance_id, "port": state.port}))
        state.selected_layout = selected
        # Uvicorn closes its listener. Keep the original port reserved for the next layout.
        with endpoint.dup() as listener:
            server.run(sockets=[listener])
        if not server.started:
            raise RuntimeError(f"TermGrid server failed to start on port {state.port}")
        if state.next_layout is not None and not state.disconnected:
            raise RuntimeError("Could not verify that all terminals disconnected. Team switch cancelled.")
        return state.next_layout, endpoint
    finally:
        try:
            if control_path is not None:
                control_path.unlink(missing_ok=True)
        finally:
            state.selected_layout = None
            state.shutdown = None
            state.control_token = None
            state.port = None
            try:
                team.release(state.panes.values())
            finally:
                lock.close()


if __name__ == "__main__":
    main()
