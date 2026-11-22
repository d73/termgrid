"""Apply an optional launch configuration before importing the application."""
import json
import os
import sys
from pathlib import Path


def apply_config(path, env):
    config_path = Path(path).resolve()
    config = json.loads(config_path.read_text(encoding="utf-8"))
    if not isinstance(config, dict) or set(config) - {"profile", "port", "data_dir", "codex_workers", "panes", "workspaces", "templates", "agents", "launcher", "consoles"}:
        raise ValueError("Invalid configuration fields")
    compact = 'agents' in config
    generic_layout = config.get('profile') == 'generic' and 'consoles' in config
    if 'consoles' in config and not compact and not generic_layout:
        raise ValueError('consoles requires agents')
    if compact and ('panes' in config or 'templates' in config or 'codex_workers' in config):
        raise ValueError('agents cannot be combined with panes, templates or codex_workers')
    if not compact and not generic_layout and not {"profile", "port", "data_dir"} <= set(config):
        raise ValueError("Invalid configuration fields")
    profile = config.get("profile", "ai")
    port = config.get("port", 8792 if profile == "generic" else 8791)
    data_dir = config.get("data_dir", "data/generic" if profile == "generic" else "data")
    if profile not in ("ai", "generic") or type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid profile or port")
    if not isinstance(data_dir, str) or not data_dir.strip():
        raise ValueError("Invalid data_dir")
    if ('panes' in config) != ('workspaces' in config) or ('panes' in config and (profile != 'ai' or not isinstance(config['panes'], list) or not isinstance(config['workspaces'], list))):
        if not compact and not generic_layout:
            raise ValueError("panes and workspaces must both be lists for AI configuration")
    if compact and (profile != 'ai' or not isinstance(config['agents'], list) or not isinstance(config.get('workspaces'), list)):
        raise ValueError('agents and workspaces must be lists for AI configuration')
    if generic_layout and (not isinstance(config['consoles'], list) or not isinstance(config.get('workspaces'), list)):
        raise ValueError('consoles and workspaces must be lists for generic configuration')
    workers = config.get("codex_workers")
    if workers is not None and (profile != "ai" or type(workers) is not int or workers != 8):
        raise ValueError("codex_workers must be 8 for the AI profile")
    prefix = "TERMGRID_" + profile.upper()
    same_profile = env.get("TERMGRID_PROFILE", "ai") == profile
    inherited_port = env.get("TERMGRID_PORT") if same_profile else None
    inherited_data = env.get("TERMGRID_DATA_DIR") if same_profile else None
    env["TERMGRID_PROFILE"] = profile
    env["TERMGRID_PORT"] = str(port) if 'panes' in config or compact else (env.get(prefix + "_PORT") or inherited_port or str(port))
    env["TERMGRID_DATA_DIR"] = str((config_path.parent / data_dir).resolve()) if 'panes' in config or compact else (env.get(prefix + "_DATA_DIR") or inherited_data or str((config_path.parent / data_dir).resolve()))
    if 'panes' in config or compact or generic_layout:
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
        from backend.error_report import report
        root = Path(__file__).resolve().parent.parent
        log_dir = root / "data"
        message = f"TermGrid launch configuration failed ({Path(config).resolve() if config else 'no configuration file'}): {exc}"
        try:
            log_dir.mkdir(exist_ok=True)
            with (log_dir / "launcher.log").open("a", encoding="utf-8") as log:
                print(message, file=log)
        except OSError as log_error:
            message += f"\nCould not write {log_dir / 'launcher.log'}: {log_error}"
        report(message)
        return 1


if __name__ == "__main__":
    sys.exit(main())
