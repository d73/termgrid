"""Apply an optional launch configuration before importing the application."""
import json
import os
import sys
from pathlib import Path


def apply_config(path, env):
    config_path = Path(path).resolve()
    config = json.loads(config_path.read_text(encoding="utf-8"))
    if not isinstance(config, dict) or not {"profile", "port", "data_dir"} <= set(config) or set(config) - {"profile", "port", "data_dir", "codex_workers", "panes", "workspaces", "templates"}:
        raise ValueError("Invalid configuration fields")
    profile, port, data_dir = config["profile"], config["port"], config["data_dir"]
    if profile not in ("ai", "generic") or type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid profile or port")
    if not isinstance(data_dir, str) or not data_dir.strip():
        raise ValueError("Invalid data_dir")
    if ('panes' in config) != ('workspaces' in config) or ('panes' in config and (profile != 'ai' or not isinstance(config['panes'], list) or not isinstance(config['workspaces'], list))):
        raise ValueError("panes and workspaces must both be lists for AI configuration")
    workers = config.get("codex_workers")
    if workers is not None and (profile != "ai" or type(workers) is not int or workers != 8):
        raise ValueError("codex_workers must be 8 for the AI profile")
    prefix = "TERMGRID_" + profile.upper()
    same_profile = env.get("TERMGRID_PROFILE", "ai") == profile
    inherited_port = env.get("TERMGRID_PORT") if same_profile else None
    inherited_data = env.get("TERMGRID_DATA_DIR") if same_profile else None
    env["TERMGRID_PROFILE"] = profile
    env["TERMGRID_PORT"] = str(port) if 'panes' in config else (env.get(prefix + "_PORT") or inherited_port or str(port))
    env["TERMGRID_DATA_DIR"] = str((config_path.parent / data_dir).resolve()) if 'panes' in config else (env.get(prefix + "_DATA_DIR") or inherited_data or str((config_path.parent / data_dir).resolve()))
    if 'panes' in config:
        env['TERMGRID_INSTANCE_CONFIG'] = str(config_path)
    else:
        env.pop('TERMGRID_INSTANCE_CONFIG', None)
    if workers:
        env["TERMGRID_CODEX_WORKERS"] = str(workers)
    else:
        env.pop("TERMGRID_CODEX_WORKERS", None)


def main():
    try:
        config = os.environ.pop("TERMGRID_LAUNCH_CONFIG", None)
        if config:
            apply_config(config, os.environ)
        from backend.launcher import main as launch
        return launch()
    except (OSError, ValueError) as exc:
        root = Path(__file__).resolve().parent.parent
        log_dir = root / "data"
        log_dir.mkdir(exist_ok=True)
        with (log_dir / "launcher.log").open("a", encoding="utf-8") as log:
            print(f"termgrid launch configuration failed: {exc}", file=log)
        return 1


if __name__ == "__main__":
    sys.exit(main())
