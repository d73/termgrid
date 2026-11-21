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
            "title": "Launcher",
            "role": "launcher",
            "command": [console, "/d", "/q", "/k"],
            "cwd": str(project_root.parent),
            "autoStart": True,
            "startSupportServices": True,
        }
    ]
    for pane_id, title, role in [
        ("claude", "Claude", "claude"),
        ("agy", "Agy", "antigravity"),
        ("codex-1", "Codex 1", "codex"),
        ("codex-2", "Codex 2", "codex"),
    ]:
        command = [str(agent_python), str(wrapper), role, "--label", title]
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


def ensure_default_panes(path, project_root, env=None):
    """Create defaults once; a pre-existing file is never modified or replaced."""
    path = Path(path)
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as file:
            temp_name = file.name
            json.dump(make_default_panes(project_root, env), file, indent=2)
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
