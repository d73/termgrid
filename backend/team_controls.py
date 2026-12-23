"""Settings actions for the layout serving this browser session."""
import asyncio
import http.client
import json
import re
from pathlib import Path

from backend import picker
from backend.chat_profile import chat_environment
from backend.layout_runtime import LayoutRuntime
from backend.lifecycle import Phase, session_review
from backend.paths import managed_team
from backend.team_store import TeamConflict


def stop_chat(runtime, *, expected_pid=None):
    env = chat_environment(runtime.root, runtime.path)
    logs = Path(env["DTU_CHAT_HOME"]) / "logs"
    endpoint = picker.endpoint_from(logs / "web-port-runtime.json")
    if (not endpoint or endpoint["port"] != runtime.chat_port
            or (expected_pid is not None and endpoint["pid"] != expected_pid)):
        raise TeamConflict("The team chat endpoint changed. Reopen the team.")
    # Use the same loopback operator session as the settings page. Check the
    # profile and process on the same connection before submitting the action.
    connection = http.client.HTTPConnection("127.0.0.1", runtime.chat_port, timeout=3)
    try:
        connection.request("GET", "/")
        page = connection.getresponse()
        token = re.search(rb'window\.__SESSION_TOKEN__="([0-9a-f]{64})"', page.read())
        if page.status != 200 or not token:
            raise TeamConflict("Local aiChat operator session unavailable.")
        connection.request("GET", "/api/ready")
        response = connection.getresponse()
        info = json.loads(response.read(16384))
        if (response.status != 200 or not connection.sock or not isinstance(info, dict)
                or info.get("service") != "aichat"
                or info.get("profile") != env["DTU_CHAT_ID"] or info.get("pid") != endpoint["pid"]
                or info.get("ready") is not True or info.get("mcp_port") != endpoint["mcp_port"]):
            raise TeamConflict("Could not verify this team's aiChat process.")
        connection.request("POST", "/api/settings/server", b'{"action":"shutdown"}',
                           {"Content-Type": "application/json", "X-Session-Token": token[1].decode()})
        if connection.getresponse().status != 202:
            raise TeamConflict("aiChat declined the shutdown request.")
    except (http.client.HTTPException, OSError, ValueError) as exc:
        raise TeamConflict("Could not confirm aiChat shutdown. Check the team before retrying.") from exc
    finally:
        connection.close()
    return logs / "server.lock"


async def team_action(state, body):
    runtime = state.layout
    team = managed_team(runtime.root, runtime.path)
    action = body.get("action")
    if not team or body.get("team") != team or action not in ("reload", "restart", "shutdown"):
        raise ValueError("Choose an action for the current team.")
    if state.restarting or state.lifecycle.phase is not Phase.RUNNING:
        raise TeamConflict("Another team operation is in progress.")
    if action != "reload":
        if not state.shutdown or not runtime.chat_port or any(p.action_gate.locked() for p in state.panes.values()):
            raise TeamConflict("Team controls unavailable. Wait for terminal operations to finish.")
        review = session_review(state)
        if "confirm" not in body:
            return review
        if body["confirm"] != review["revision"]:
            raise TeamConflict("Sessions changed. Review the team again.")
        target = None
        if action == "restart":
            runtime.check_disk()
            target = LayoutRuntime(runtime.path, runtime.root, allow_missing_workspaces=True)
            target.project = runtime.project
            target.meeting_space = runtime.meeting_space
        state.restarting = True
        try:
            # Standalone launches use an external launcher. Only mounted teams
            # have definitive ownership information for a reused chat server.
            if not state.workspace and state.progress.metadata:
                state.progress.metadata = state.progress.metadata._replace(owned=True)
            state.progress.start(state)
            if not state.progress.shared_chat:
                with state.progress.step("chat"):
                    lock = await asyncio.to_thread(stop_chat, runtime)
                    for _ in range(150):
                        if not await asyncio.to_thread(picker.locked, lock):
                            break
                        await asyncio.sleep(.2)
                    else:
                        detail = picker.chat_pid_detail(lock)
                        raise TeamConflict(f"aiChat has not stopped. TermGrid is still running. {detail}")
                    if review != session_review(state) or state.lifecycle.phase is not Phase.RUNNING:
                        raise TeamConflict("Sessions changed while aiChat stopped. TermGrid was left running.")
            state.lifecycle.disconnect(state, target)
        except BaseException:
            state.progress.close()
            raise
        finally:
            state.restarting = False
    frame = {"type": "team_action", "action": action}
    await asyncio.gather(
        *(asyncio.wait_for(ws.send_json(frame), 0.5) for ws in tuple(state.restart_clients)),
        return_exceptions=True,
    )
    return {"accepted": True}
