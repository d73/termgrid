"""Create the approved first-run team definition without overwriting user settings."""

import json
import os
import tempfile
from pathlib import Path


def make_default_panes(project_root, env=None):
    env = os.environ if env is None else env
    project_root = Path(project_root).resolve()
    agent_root = Path(env.get("TERMGRID_AGENTCHATTR_DIR") or project_root.parent / "agentchattr").resolve()
    agent_python = Path(env.get("TERMGRID_AGENT_PYTHON") or agent_root / ".venv" / "Scripts" / "python.exe").resolve()
    wrapper = agent_root / "wrapper.py"
    console = env.get("COMSPEC") or str(Path(env.get("SystemRoot", r"C:\Windows")) / "System32" / "cmd.exe")
    local = env.get("LOCALAPPDATA")
    home = Path(env.get("USERPROFILE") or Path.home())
    path_prepend = [str(home / ".local" / "bin")]
    if local:
        path_prepend.append(str(Path(local) / "agy" / "bin"))
    panes = [
        {
            "id": "launcher",
            "title": "cmd",
            "role": "launcher",
            "command": [console, "/d", "/q", "/k"],
            "cwd": str(project_root.parent),
            "autoStart": True,
            "startSupportServices": True,
        }
    ]
    for pane_id, title, role, name in [
        ("claude", "Claude", "claude", "t-claude"),
        ("agy", "Agy", "antigravity", "t-agy"),
        ("codex-1", "Codex 1", "codex", "t-c1"),
        ("codex-2", "Codex 2", "codex", "t-c2"),
    ]:
        command = [str(agent_python), str(wrapper), role, "--label", title, "--name", name]
        if role == "codex":
            command += ["--", "--no-daemon", "--approve-for-me"]
        panes.append(
            {
                "id": pane_id,
                "title": title,
                "role": role,
                "command": command,
                "cwd": str(agent_root),
                "ptyBridge": True,
                "autoStart": True,
                "pathPrepend": path_prepend,
                "env": {"AGY_CLI_DISABLE_AUTO_UPDATE": "true"},
            }
        )
    return panes


def portable_default_panes():
    """Keep machine-specific integrations as runtime tokens, never saved absolute paths."""
    panes = [
        {
            "id": "launcher",
            "title": "cmd",
            "role": "launcher",
            "command": ["${SYSTEMROOT}/System32/cmd.exe", "/d", "/q", "/k"],
            "cwd": "${WORKSPACE}",
            "autoStart": True,
            "startSupportServices": True,
        }
    ]
    for pane_id, title, role, name in [
        ("claude", "Claude", "claude", "t-claude"),
        ("agy", "Agy", "antigravity", "t-agy"),
        ("codex-1", "Codex 1", "codex", "t-c1"),
        ("codex-2", "Codex 2", "codex", "t-c2"),
    ]:
        command = [
            "${APP}/_bootstrap/python.exe",
            "${APP}/_bootstrap/wrapper_runner.py",
            "${AGENTCHATTR}/wrapper.py",
            role,
            "--label",
            title,
            "--name",
            name,
        ]
        if role == "codex":
            command += ["--", "--no-daemon", "--approve-for-me"]
        panes.append(
            {
                "id": pane_id,
                "title": title,
                "role": role,
                "command": command,
                "cwd": "${AGENTCHATTR}",
                "ptyBridge": True,
                "autoStart": True,
                "pathPrepend": ["${USERPROFILE}/.local/bin", "${LOCALAPPDATA}/agy/bin"],
                "env": {"AGY_CLI_DISABLE_AUTO_UPDATE": "true"},
            }
        )
    return panes


def resolve_portable_panes(panes, project_root, env=None):
    """Resolve known location tokens in memory; never rewrite the saved file."""
    env = os.environ if env is None else env
    root = Path(project_root).resolve()
    values = {
        "${APP}": str(root),
        "${WORKSPACE}": str(root.parent),
        "${AGENTCHATTR}": str(Path(env.get("TERMGRID_AGENTCHATTR_DIR") or root.parent / "agentchattr").resolve()),
        "${SYSTEMROOT}": env.get("SystemRoot", r"C:\Windows"),
        "${USERPROFILE}": env.get("USERPROFILE") or str(Path.home()),
        "${LOCALAPPDATA}": env.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local"),
    }

    def resolve(value):
        if isinstance(value, str):
            for token, replacement in values.items():
                if value.startswith(token):
                    return os.path.normpath(value.replace(token, replacement, 1))
        return value

    for pane in panes:
        if not isinstance(pane, dict):
            continue
        if isinstance(pane.get("command"), list):
            pane["command"] = [resolve(item) for item in pane["command"]]
        if "cwd" in pane:
            pane["cwd"] = resolve(pane["cwd"])
        if isinstance(pane.get("pathPrepend"), list):
            pane["pathPrepend"] = [resolve(item) for item in pane["pathPrepend"]]
    return panes


def generic_default_panes(project_root, env=None, portable=False):
    """A plain shell with no agent integrations or support-service side effects."""
    env = os.environ if env is None else env
    if portable:
        command = ["${SYSTEMROOT}/System32/cmd.exe", "/d", "/q", "/k"]
        cwd = "${WORKSPACE}"
    else:
        command = [env.get("COMSPEC") or str(Path(env.get("SystemRoot", r"C:\Windows")) / "System32" / "cmd.exe"), "/d", "/q", "/k"]
        cwd = str(Path(project_root).resolve().parent)
    return [{"id": "launcher", "title": "cmd", "role": "launcher", "command": command,
             "cwd": cwd, "autoStart": True, "startSupportServices": False}]


def ensure_default_panes(path, project_root, env=None, portable=False):
    """Create defaults once; a pre-existing file is never modified or replaced."""
    path = Path(path)
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as file:
            temp_name = file.name
            current_env = os.environ if env is None else env
            if current_env.get("TERMGRID_PROFILE") == "generic":
                defaults = generic_default_panes(project_root, current_env, portable)
            else:
                defaults = portable_default_panes() if portable else make_default_panes(project_root, current_env)
            json.dump(defaults, file, indent=2)
            file.write("\n")
        try:
            # On Windows rename fails if the destination exists, including when
            # two first launches race. Source and destination are on one volume.
            os.rename(temp_name, path)
            temp_name = None
        except FileExistsError:
            return False
        return True
    finally:
        if temp_name and os.path.exists(temp_name):
            os.unlink(temp_name)
