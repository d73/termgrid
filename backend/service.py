"""Run the TermGrid service and coordinate sequential layout changes."""

import json
import os
import re
import secrets
import subprocess
import time
from contextlib import ExitStack, closing, contextmanager

from backend import startup_hook
from backend.app_factory import create_app
from backend.instance import Profile, control_files
from backend.instance_lock import InstanceLock, check_service_available, service_lock, workspace_lock_path
from backend.layout_runtime import LayoutRuntime
from backend.lifecycle import Phase
from backend.paths import INSTALL_ROOT, STATIC_ROOT, managed_team, open_runtime_log, runtime_log_path, select_layout
from backend.ports import claim_port
from backend import picker
from backend.startup_hook import reject_recursive_launch, run_startup_hook
from backend.shutdown_progress import TeamInfo
from backend.state_io import write_text
from backend.team_activation import TeamLease
from backend.team_sessions import empty_layout


def main():
    reject_recursive_launch()
    path = select_layout(INSTALL_ROOT)
    managed = managed_team(INSTALL_ROOT, path) is not None
    with ExitStack() as resources:
        home = INSTALL_ROOT / "config/dtu.jsonc"
        workspace_launch = path == home
        if workspace_launch:
            # Keep the home reservation while this window switches team profiles.
            reservation = workspace_lock_path(INSTALL_ROOT, os.environ.get("DTU_HOME_SLOT", "1"))
            reservation.parent.mkdir(parents=True, exist_ok=True)
            resources.enter_context(closing(InstanceLock(reservation)))
            managed = True
        elif not managed:
            resources.enter_context(service_lock(INSTALL_ROOT))
        selected = LayoutRuntime(path, INSTALL_ROOT, allow_missing_workspaces=True, restore=not workspace_launch)
        selected.project = json.loads(os.environ.pop("TERMGRID_PROJECT", "null"))
        endpoint = None
        notice = ""
        retried = False
        while selected is not None:
            # serve_layout returns only after shutdown, lease release and profile unlock.
            if workspace_launch and not managed_team(INSTALL_ROOT, selected.path) and selected.path != home:
                selected = LayoutRuntime(home, INSTALL_ROOT, restore=False)
            app = create_app()
            state = app.state.termgrid
            state.notice = notice
            try:
                selected, endpoint = serve_layout(selected, endpoint, resources, app, managed=managed)
                notice = ""
                retried = False
            except (OSError, ValueError, RuntimeError) as exc:
                # Recover only a failed incoming launch, never a failed disconnect.
                if (endpoint is None or state.lifecycle.phase is not Phase.STARTING
                        or not managed_team(INSTALL_ROOT, selected.path)):
                    raise
                if not retried and isinstance(exc, (OSError, picker.ChatStartupFailed)):
                    # The failed mount has unwound. Preserve this window, port and selection.
                    retried = True
                    time.sleep(0.5)
                    continue
                selected = empty_layout(INSTALL_ROOT)
                notice = f"Could not start the next team. {exc}"


def report_team_switch(team, chat, port):
    import sys

    # In-app switches reuse the TermGrid process after the native launcher exits.
    executable = os.path.join(os.environ["ProgramFiles"], "DLBD", "daemon.exe")
    try:
        subprocess.run([executable, "set-dtu", team, str(chat["pid"]), str(chat["port"]),
                        str(os.getpid()), str(port)], check=True, timeout=9, capture_output=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
        return "ok"
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"Could not register {team} with DLBD: {exc}", file=sys.stderr)
        return "failed"


def log_launch(profile, started, timings):
    # server.run blocks until the next layout or shutdown.
    record = {"timestamp": time.time(), "pid": os.getpid(), **timings,
              "pre_serve_ms": round((time.perf_counter() - started) * 1000, 2)}
    try:
        path = runtime_log_path(INSTALL_ROOT, "launch.jsonl", profile.name)
        with open_runtime_log(path, encoding="utf-8") as stream:
            print(json.dumps(record), file=stream)
    except OSError:
        pass  # Diagnostics must never prevent startup.


def stop_launcher_tree(child):
    from pathlib import Path

    if child.poll() is not None:
        return
    # Popen holds the original launcher handle. Target its tree so the venv
    # redirector and server exit together, even when they have different PIDs.
    subprocess.run(
        [Path(os.environ["SystemRoot"]) / "System32/taskkill.exe", "/T", "/F", "/PID", str(child.pid)],
        creationflags=subprocess.CREATE_NO_WINDOW, capture_output=True, timeout=5, check=False,
    )
    child.wait(timeout=5)


def recover_owned_chat(runtime, child, endpoint, *, force):
    """Only escalate for the original mounted server, never a reused port or PID."""
    from pathlib import Path

    from backend.chat_profile import chat_environment
    from backend.chat_recovery import owns_file, signal_shutdown, verified_owner

    env = chat_environment(runtime.root, runtime.path)
    lock = Path(env["DTU_CHAT_HOME"]) / "logs/server.lock"
    with verified_owner(lock, env["DTU_CHAT_ID"]) as target:
        if child.poll() is not None:
            return
        if target is None:
            if not force:
                return
            raise RuntimeError("Cannot verify the stalled chat server.")
        handle, owner = target
        if (any(owner.get(key) != endpoint[key] for key in ("pid", "port", "mcp_port"))
                or not owns_file(handle, owner, lock)):
            raise RuntimeError("The chat server changed during shutdown.")
        if not force:
            signal_shutdown(owner)
            return
        stop_launcher_tree(child)
        if picker.locked(lock):
            raise RuntimeError("The chat server lock is still held after shutdown.")


def close_owned_chat(runtime, child, endpoint):
    """Only stop a chat process started by this mount, never a reused endpoint."""
    from backend.team_controls import stop_chat
    from backend.team_store import TeamConflict

    if child.poll() is not None:
        return
    if endpoint is None:
        # Startup failed before readiness. Only the spawned launcher is known.
        stop_launcher_tree(child)
        return
    try:
        stop_chat(runtime, expected_pid=endpoint["pid"])
    except TeamConflict as exc:
        # A previous shutdown may already have closed the HTTP listener.
        # Keep identity mismatches and explicit refusals fatal.
        if not isinstance(exc.__cause__, (ConnectionError, TimeoutError)):
            raise
        recover_owned_chat(runtime, child, endpoint, force=False)
    try:
        child.wait(timeout=5)
    except subprocess.TimeoutExpired:
        recover_owned_chat(runtime, child, endpoint, force=True)


@contextmanager
def layout_resources(selected, endpoint, resources, state, *, managed, shutdown):
    import sys

    from backend.control import ServiceStartupEvents

    started = time.perf_counter()
    timings = {}
    startup_events = ServiceStartupEvents()
    profile = Profile.for_launch(INSTALL_ROOT, selected.config)
    data = profile.data
    defaults = selected.config._defaults
    data.mkdir(parents=True, exist_ok=True)
    if not (STATIC_ROOT / "index.html").is_file():
        raise RuntimeError(f"Frontend not installed: {STATIC_ROOT / 'index.html'}")
    preferred = os.environ.pop("TERMGRID_RESTART_PORT", "")
    preferred = int(preferred) if re.fullmatch(r"[0-9]{1,5}", preferred) else None
    # Release the control record, team lease and profile lock in that order.
    with ExitStack() as ownership:
        owner = {"layoutPath": str(selected.path), "instanceId": state.instance_id}
        progress = state.progress
        ownership.callback(progress.close)
        profile_lock = InstanceLock(profile.lock, owner)
        ownership.callback(progress.run, "profile", profile_lock.close)
        if managed:
            # A standalone service checks for profile locks after taking its global lock.
            # Check in the opposite order here so concurrent starts cannot bypass it.
            check_service_available(INSTALL_ROOT)
        selected.check_disk()
        handoff = None
        team = TeamLease(INSTALL_ROOT)
        ownership.callback(progress.run, "team", team.release, state.panes.values())
        if managed_team(INSTALL_ROOT, selected.path):
            os.environ.pop("DTU_GRID_REPORT", None)
            supplied = json.loads(os.environ.pop("DTU_CHAT_ENDPOINT", "null"))
            before = time.perf_counter()
            options = {}
            chat_endpoint = None
            owned_chat = False
            if state.workspace:
                def track_chat(child):
                    nonlocal owned_chat
                    owned_chat = True
                    ownership.callback(progress.run, "chat", lambda: close_owned_chat(selected, child, chat_endpoint))
                options["on_spawn"] = track_chat
            deployment = getattr(state.workspace, "deployment", None)
            if deployment:
                deployment.index += 1
            chat, chat_endpoint = picker.prepare(selected.path, lambda message: None, supplied, **options)
            if deployment:
                deployment.index += 1
            timings["chat_ms"] = round((time.perf_counter() - before) * 1000, 2)
            if supplied is None:
                handoff = (chat["DTU_CHAT_TEAM"], chat_endpoint)
            previous = {key: os.environ.get(key) for key in chat}

            def restore_environment():
                for key, value in previous.items():
                    if value is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = value

            ownership.callback(restore_environment)
            os.environ.update(chat)
            selected.chat_port = int(chat["AICHAT_PORT"])
        before = time.perf_counter()
        team.acquire(selected.config, project=selected.project)
        if team.lock is not None:
            progress.metadata = TeamInfo(
                chat["DTU_CHAT_TEAM"], team.meeting_space or "aiChat", chat_endpoint["pid"],
                owned_chat, team.lock.file.name, str(profile.lock),
            )
        timings["lease_ms"] = round((time.perf_counter() - before) * 1000, 2)
        if sys.stdout is None or sys.stderr is None:
            log_path = runtime_log_path(INSTALL_ROOT, "termgrid.log", profile.name)
            stream = open_runtime_log(log_path, encoding="utf-8", buffering=1)
            sys.stdout = sys.stderr = stream
        try:
            if selected.config.startup_cmd:
                startup_events.report('sync', 'started')
                try:
                    selected.check_disk()
                    run_startup_hook(selected.config, INSTALL_ROOT)
                    # The hook may provision workspace folders. Check the same layout again before spawning.
                    verified = LayoutRuntime(selected.path, INSTALL_ROOT)
                    selected.check_disk()
                    verified.meeting_space = selected.meeting_space
                    verified.chat_port = selected.chat_port
                    selected = verified
                except Exception as exc:
                    prefix = f'startup_cmd timed out after {startup_hook.HOOK_TIMEOUT:g} seconds ('
                    startup_events.report('sync', 'timeout' if str(exc).startswith(prefix) else 'failed')
                    raise
                startup_events.report('sync', 'passed')
            elif not managed_team(INSTALL_ROOT, selected.path):
                selected.prepare_workspaces(selected.config)
            builder_choice = os.environ.pop('DTU_CHAT_FIRST', None)
            chat_first = os.environ.pop('TERMGRID_CHAT_FIRST', '') == '1'
            if endpoint is not None and selected.team_session:
                # A switch may only open the space reviewed for this exact team.
                space = team.meeting_space or "aiChat"
                if selected.meeting_space and selected.meeting_space != space:
                    selected.open_team_workspaces(None)
                elif selected.config.startup_cmd:
                    # Rebuilding after the hook discarded the prepared tabs.
                    selected.open_team_workspaces(selected.meeting_space)
            elif selected.chat_port and chat_first:
                selected.open_chat_first(team.meeting_space or "aiChat")
            elif builder_choice is not None:
                selected.skip_restored_chat()
            startup_events.report('service', 'started')
        finally:
            startup_events.close()
        for stale in control_files(data):
            stale.unlink(missing_ok=True)
        if endpoint is None:
            endpoint = resources.enter_context(claim_port(
                profile.name, selected.path, fixed=selected.config.port,
                minimum=defaults["min_port"], maximum=defaults["max_port"], preferred=preferred,
                dynamic_fallback=managed,
            ))
        state.port = endpoint.getsockname()[1]

        def clear_control():
            state.selected_layout = None
            state.shutdown = None
            state.control_token = None
            state.port = None

        ownership.callback(clear_control)
        state.shutdown = shutdown
        state.control_token = secrets.token_urlsafe(32)
        control_path = data / f".termgrid-control-{state.port}.json"
        ownership.callback(progress.run, "control", control_path.unlink, missing_ok=True)
        write_text(control_path, json.dumps({"token": state.control_token, "layoutPath": str(selected.path),
                                             "instanceId": state.instance_id, "port": state.port}))
        state.selected_layout = selected
        if handoff:
            before = time.perf_counter()
            timings["dlbd"] = report_team_switch(*handoff, state.port)
            timings["dlbd_ms"] = round((time.perf_counter() - before) * 1000, 2)
        if managed:
            log_launch(profile, started, timings)
        yield endpoint


def serve_layout(selected, endpoint, resources, app, *, managed=False):
    import uvicorn

    from backend.workspace_session import WorkspaceSession

    state = app.state.termgrid

    def shut_down():
        server.should_exit = True

    with layout_resources(selected, endpoint, resources, state, managed=managed, shutdown=shut_down) as endpoint:
        if selected.path == INSTALL_ROOT / "config/dtu.jsonc":
            state.workspace = WorkspaceSession(app, endpoint, layout_resources)
        # Windows Proactor can fail to detach a reset socket. Keep the bounded Selector shutdown.
        server = uvicorn.Server(uvicorn.Config(
            app, host="127.0.0.1", port=state.port, proxy_headers=False, access_log=False,
            loop="asyncio:SelectorEventLoop" if os.name == "nt" else "auto",
            timeout_graceful_shutdown=5,
        ))

        # Uvicorn closes its listener. Keep the original port reserved for the next layout.
        with endpoint.dup() as listener:
            server.run(sockets=[listener])
        if not server.started:
            raise RuntimeError(f"TermGrid server failed to start on port {state.port}")
        return state.lifecycle.next_layout(), endpoint


if __name__ == "__main__":
    main()
