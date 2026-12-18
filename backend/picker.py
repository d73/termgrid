"""Prepare the selected profile before the Windows picker hands off to start.bat."""

import argparse
import http.client
import json
import os
import re
import subprocess
from pathlib import Path

from backend.config_defaults import load_defaults_document
from backend.jsonc import Document
from backend.layout_config import load_layout
from backend.paths import app_root, select_layout
from backend.rules_file_lookup import readable_rules_file
from backend.team_activation import validate_profile

ACTIONS = ("startIfNeeded", "restart", "none")


def options(document):
    launcher = document.get("launcher", {})
    if not isinstance(launcher, dict) or launcher.keys() - {"aiChat"}:
        raise ValueError("launcher must be an object containing only aiChat")
    chat = launcher.get("aiChat", {})
    if not isinstance(chat, dict):
        raise ValueError("launcher.aiChat must be an object")
    unknown = chat.keys() - {"enabled", "action", "url", "directory", "rulesFile", "openBrowser"}
    if unknown:
        raise ValueError(f"Unknown launcher.aiChat setting: {sorted(unknown)[0]}")
    return chat


def settings(defaults, profile):
    chat = options(defaults) | options(profile)
    for key in ("enabled", "openBrowser"):
        if type(chat.get(key)) is not bool:
            raise ValueError(f"launcher.aiChat.{key} must be a boolean")
    if chat.get("action") not in ACTIONS:
        raise ValueError(f"launcher.aiChat.action must be one of {ACTIONS}")
    match = re.fullmatch(r"http://(?:127\.0\.0\.1|localhost):([1-9][0-9]{0,4})/?", str(chat.get("url")))
    if not match or not 1024 <= int(match[1]) <= 65535:
        raise ValueError("launcher.aiChat.url must be a local HTTP origin with port 1024–65535")
    chat["url"] = chat["url"].rstrip("/")
    if not chat["enabled"]:
        chat["action"] = "none"
    return chat


def ready(url):
    port = int(url.rsplit(":", 1)[1])
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        connection.request("GET", "/api/ready")
        response = connection.getresponse()
        if response.status == 200:
            raw = response.read(16385)
            if len(raw) > 16384:
                raise ValueError("readiness response too large")
            body = json.loads(raw)
            if (isinstance(body, dict) and body.get("service") in ("aichat", "dchatroom")
                    and body.get("ready") is True):
                return True
    except ConnectionRefusedError:
        return False
    except (OSError, ValueError, http.client.HTTPException) as exc:
        raise RuntimeError(f"Cannot verify aiChat at {url}: {exc}") from exc
    finally:
        connection.close()
    raise RuntimeError(f"{url} is occupied but did not report a ready aiChat room. Check the configured port.")


def run_controller(directory, action, rules):
    controller = directory / "windows" / "server_ctl.ps1"
    if not controller.is_file():
        raise ValueError(f"Missing aiChat controller: {controller}")
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    command = [powershell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
               "-File", controller, action]
    if rules:
        command.extend(["-RulesFile", rules])
    try:
        result = subprocess.run(command, cwd=controller.parent, capture_output=True, timeout=90,
                                stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"aiChat {action} timed out. Check the room before retrying.") from exc
    if result.returncode:
        detail = (result.stderr or result.stdout).decode(errors="replace").strip()
        raise RuntimeError(f"aiChat {action} failed (exit {result.returncode}).\n{detail[-3000:]}")


def prepare(chat, layout, decision):
    action, url = chat["action"], chat["url"]
    if action == "none":
        return 0, ""
    running = ready(url)
    if decision == "reuse":
        if not running:
            raise RuntimeError(f"aiChat is no longer ready at {url}")
        return 0, url if chat["openBrowser"] else ""

    def resolve(value):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Expected a nonempty launcher path")
        value = value.replace("${config_dir}", str(layout.path.parent)).replace("${APP}", str(app_root()))
        if "${CHATROOM_DIR}" in value:
            directory = layout.catalog.bindings.values.get("CHATROOM_DIR")
            if directory:
                value = value.replace("${CHATROOM_DIR}", str(app_root() / directory))
        if "${" in value:
            raise ValueError(f"Unresolved launcher path: {value}")
        return Path(os.path.abspath(layout.path.parent / value))

    rules = readable_rules_file(resolve(chat["rulesFile"])) if chat.get("rulesFile") is not None else None
    if not rules and chat.get("rulesFile") not in (None, "${config_dir}/rules.txt"):
        raise ValueError(f"Missing aiChat rules file: {chat['rulesFile']}")
    if running and decision != "confirm" and (rules or action == "restart"):
        detail = f"Apply {rules}?" if rules else "Restart the running room?"
        return 2, f"aiChat is running at {url}. {detail}"
    if not running or decision == "confirm":
        run_controller(resolve(chat.get("directory")), "restart" if running else "start", rules)
        if not ready(url):
            raise RuntimeError(f"aiChat did not start at {url}. Check that both apps use the same port.")
    return 0, url if chat["openBrowser"] else ""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--decision", choices=("preview", "launch", "confirm", "reuse"), required=True)
    parser.add_argument("--action", choices=ACTIONS)
    parser.add_argument("--browser", choices=("0", "1"))
    args = parser.parse_args()
    try:
        root = app_root()
        path = select_layout(root, args.config)
        defaults = load_defaults_document(root)
        document = Document(path)
        chat = settings(defaults.object_value(), document.object_value())
        if args.decision == "preview":
            status = "Disabled"
            if chat["action"] != "none":
                try:
                    status = "Ready" if ready(chat["url"]) else "Stopped"
                except RuntimeError:
                    status = "Unavailable"
            result = 0, f"{chat['action']}\n{int(chat['openBrowser'])}\n{status}   {chat['url']}"
        else:
            layout = load_layout(path, source=document.source, defaults=defaults, offline=True,
                                 allow_missing_workspaces=True)
            validate_profile(root, layout)
            if args.action:
                chat["action"] = args.action
            if args.browser:
                chat["openBrowser"] = args.browser == "1"
            result = prepare(chat, layout, args.decision)
    except (OSError, ValueError, RuntimeError) as exc:
        result = 1, str(exc)
    args.output.write_text(result[1], encoding="utf-8")
    return result[0]


if __name__ == "__main__":
    raise SystemExit(main())
