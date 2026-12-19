"""Start aiChat only if needed, then release the Windows picker to launch TermGrid."""

import argparse
import http.client
import json
import os
import subprocess
import time
from pathlib import Path

from backend.paths import app_root


def dashboard_port():
    connection = http.client.HTTPConnection("127.0.0.1", 4100, timeout=4)
    try:
        connection.request("GET", "/api/services")
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status}")
        data = json.loads(response.read(1048576))
        if isinstance(data, dict) and isinstance(data.get("services"), list):
            for service in data["services"]:
                if isinstance(service, dict) and service.get("id") == "aichat":
                    port = service.get("port")
                    if type(port) is int and 1024 <= port <= 65535:
                        return port
        raise ValueError("no aiChat port in the service list")
    finally:
        connection.close()


def ready(port):
    """Return False for stopped, None for starting, True for ready."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        connection.request("GET", "/api/ready")
        response = connection.getresponse()
        if response.status in (200, 503):
            body = json.loads(response.read(16384))
            if isinstance(body, dict) and body.get("service") in ("aichat", "dchatroom"):
                if response.status == 200 and body.get("ready") is True:
                    return True
                if body.get("ready") is False:
                    return None
    except ConnectionRefusedError:
        return False
    except (TimeoutError, ConnectionResetError, http.client.RemoteDisconnected):
        return None
    except (OSError, ValueError, http.client.HTTPException) as exc:
        raise RuntimeError(f"Cannot verify aiChat on port {port}: {exc}") from exc
    finally:
        connection.close()
    raise RuntimeError(f"Port {port} is occupied but did not return an aiChat readiness response.")


def start_chat(directory, rules):
    controller = directory / "windows" / "server_ctl.ps1"
    if not controller.is_file():
        raise ValueError(f"Missing aiChat controller: {controller}")
    powershell = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    command = [powershell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
               "-File", controller, "start"]
    if rules.is_file():
        command.extend(["-RulesFile", rules])
    try:
        result = subprocess.run(command, cwd=controller.parent, capture_output=True, timeout=90,
                                stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("aiChat startup timed out after 90 seconds.") from exc
    if result.returncode:
        detail = (result.stderr or result.stdout).decode(errors="replace").strip()
        raise RuntimeError(f"aiChat start failed (exit {result.returncode}).\n{detail[-3000:]}")


def prepare(profile, report):
    report("Checking myDash on port 4100…")
    try:
        port = dashboard_port()
    except (OSError, ValueError, RuntimeError, http.client.HTTPException) as exc:
        report(f"myDash check failed: {exc}. Using aiChat port 8338.")
        port = 8338
    report(f"Checking aiChat on port {port}…")
    state = ready(port)
    if state is False:
        report("Starting aiChat…")
        start_chat(app_root().parent / "aiChat", profile.with_name("rules.txt"))
    if state is not True:
        report(f"Waiting for aiChat on port {port}…")
        deadline = time.monotonic() + 60
        while not ready(port):
            if time.monotonic() >= deadline:
                raise RuntimeError(f"aiChat on port {port} was not ready after 60 seconds.")
            time.sleep(0.5)
    report("aiChat is ready.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    def report(message):
        with args.output.open("a", encoding="utf-8") as output:
            print(message, file=output)

    try:
        prepare(args.config, report)
    except (OSError, ValueError, RuntimeError) as exc:
        report(f"Error: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
