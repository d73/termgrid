"""Start aiChat only if needed, then release the Windows picker to launch TermGrid."""

import argparse
import http.client
import json
import os
import subprocess
import time
from contextlib import closing
from pathlib import Path

from backend.chat_profile import chat_environment
from backend.instance_lock import InstanceLock, lock_owner, locked
from backend.paths import app_root, runtime_dir
from backend.state_io import write_text


class ChatStartupFailed(RuntimeError):
    pass


def ready(endpoint, identity):
    connection = http.client.HTTPConnection("127.0.0.1", endpoint["port"], timeout=2)
    try:
        connection.request("GET", "/api/ready")
        response = connection.getresponse()
        if response.status != 200:
            return False
        body = json.loads(response.read(16384))
        return (isinstance(body, dict) and body.get("service") == "aichat"
                and body.get("ready") is True and body.get("profile") == identity
                and body.get("pid") == endpoint["pid"] and body.get("mcp_port") == endpoint["mcp_port"])
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def endpoint_from(path):
    try:
        data = json.loads(path.read_bytes())
    except (FileNotFoundError, ValueError):
        return None
    return endpoint_fields(data)


def endpoint_fields(data):
    if (isinstance(data, dict) and type(data.get("pid")) is int and data["pid"] > 0
            and all(type(data.get(k)) is int and 1024 <= data[k] <= 65535 for k in ("port", "mcp_port"))
            and data["port"] != data["mcp_port"]):
        return {key: data[key] for key in ("pid", "port", "mcp_port")}
    return None


def current_endpoint(runtime, lock, identity):
    endpoint = endpoint_from(runtime)
    owner = lock_owner(lock)
    alternate = endpoint_fields(owner)
    if (alternate and alternate != endpoint and owner.get("profile") == identity
            and locked(lock) and ready(alternate, identity) and lock_owner(lock) == owner):
        # Restore discovery only after a live, profile-specific handshake.
        write_text(runtime, json.dumps(dict(alternate, host="127.0.0.1")))
        return alternate
    return endpoint


def chat_pid_detail(lock):
    pid = lock_owner(lock).get("pid")
    if type(pid) is not int or pid <= 0:
        try:
            endpoint = endpoint_from(lock.with_name("web-port-runtime.json"))
        except OSError:
            endpoint = None
        if not endpoint:
            return "aiChat PID unavailable."
        pid = endpoint["pid"]
    return f"Last recorded aiChat PID {pid}."


def prepare(profile, report, supplied=None, *, on_spawn=None):
    root = app_root()
    env = chat_environment(root, profile)
    home = Path(env["DTU_CHAT_HOME"])
    runtime = home / "logs/web-port-runtime.json"
    lock = home / "logs/server.lock"
    with closing(InstanceLock.wait(home / "logs/launch.lock", 60)):
        endpoint = current_endpoint(runtime, lock, env["DTU_CHAT_ID"])
        if supplied is not None and (not endpoint or supplied != endpoint):
            raise RuntimeError(f"The launcher and aiChat endpoints disagree. {chat_pid_detail(lock)}")
        if not endpoint or not ready(endpoint, env["DTU_CHAT_ID"]):
            if supplied is not None:
                raise RuntimeError(f"The supplied aiChat endpoint is no longer ready (supplied PID {endpoint['pid']}).")
            if locked(lock):
                from backend.chat_recovery import recover_chat

                identity = env["DTU_CHAT_ID"]
                data = runtime_dir(root)

                def recovered():
                    current = current_endpoint(runtime, lock, identity)
                    return current and ready(current, identity)

                def active():
                    return (locked(data / f".termgrid-{identity}.lock")
                            or locked(data / ".termgrid-team.lock"))

                recover_chat(lock, identity, recovered, active)
                endpoint = endpoint_from(runtime)
                if endpoint and ready(endpoint, identity):
                    env.update(AICHAT_PORT=str(endpoint["port"]), AICHAT_MCP_HTTP_PORT=str(endpoint["mcp_port"]))
                    return env, endpoint
                if locked(lock):
                    raise RuntimeError(f"Cannot safely replace this team's chat server. {chat_pid_detail(lock)}")
            report("Starting aiChat for " + env["DTU_CHAT_TEAM"])
            directory = root.parent / "aiChat"
            command = [directory / ".venv/Scripts/python.exe", "-B", directory / "scripts/run.py", "--dtu"]
            rules = profile.with_name("rules.txt")
            if rules.is_file():
                command.extend(["--rules-file", rules])
            log = home / "logs/startup.log"
            with log.open("ab") as output:
                child = subprocess.Popen(command, cwd=directory, env=os.environ | env,
                                         creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.DEVNULL,
                                         stdout=output, stderr=subprocess.STDOUT)
            if on_spawn:
                on_spawn(child)
            deadline = time.monotonic() + 60
            while child.poll() is None and time.monotonic() < deadline:
                current = current_endpoint(runtime, lock, env["DTU_CHAT_ID"])
                if current and current != endpoint and ready(current, env["DTU_CHAT_ID"]):
                    endpoint = current
                    break
                time.sleep(0.25)
            else:
                if child.poll() is None and not on_spawn:
                    child.terminate()
                    child.wait(timeout=5)
                raise ChatStartupFailed("The team chat server did not finish starting.")
        report(f"aiChat PID {endpoint['pid']} ready on port {endpoint['port']}")
        env.update(AICHAT_PORT=str(endpoint["port"]), AICHAT_MCP_HTTP_PORT=str(endpoint["mcp_port"]))
        return env, endpoint


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--endpoint", type=Path)
    args = parser.parse_args()

    def report(message):
        with args.output.open("a", encoding="utf-8") as output:
            print(message, file=output)

    try:
        _, endpoint = prepare(args.config, report)
        if args.endpoint:
            write_text(args.endpoint, json.dumps(endpoint))
    except (OSError, ValueError, RuntimeError) as exc:
        report(f"Error: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
