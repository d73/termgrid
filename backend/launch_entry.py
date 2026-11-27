"""Apply an optional launch configuration before importing the application."""
import json
import os
import sys
from pathlib import Path
from backend.config_defaults import profile_defaults, resolve_app_path
from backend.paths import app_root


def apply_config(path, env):
    config_path = Path(path).resolve()
    config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    allowed = {"profile", "port", "data_dir", "panes", "pane_templates", "workspaces",
               "keep_running_without_browser"}
    if not isinstance(config, dict) or set(config) - allowed:
        raise ValueError("Invalid configuration fields")
    profile = config.get("profile")
    if profile not in ("ai", "generic"):
        raise ValueError("Invalid profile")
    keep_running = config.get("keep_running_without_browser", False)
    if type(keep_running) is not bool or (keep_running and profile != "ai"):
        raise ValueError("keep_running_without_browser must be a boolean and can only be enabled for AI")
    defaults = profile_defaults(profile) if "port" not in config or "data_dir" not in config else {}
    port = config.get("port", defaults.get("port"))
    data_dir = config.get("data_dir", defaults.get("data_dir"))
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid port")
    if not isinstance(data_dir, str) or not data_dir.strip():
        raise ValueError("Invalid data_dir")
    if not isinstance(config.get('panes'), list) or not isinstance(config.get('workspaces'), list):
        raise ValueError("panes and workspaces must be lists")
    resolved_data = resolve_app_path(data_dir)
    if not Path(resolved_data).is_absolute():
        resolved_data = str((config_path.parent / resolved_data).resolve())
    env["TERMGRID_PROFILE"] = profile
    env["TERMGRID_PORT"] = str(port)
    env["TERMGRID_DATA_DIR"] = resolved_data
    env["TERMGRID_KEEP_RUNNING_WITHOUT_BROWSER"] = "1" if keep_running else "0"
    env['TERMGRID_INSTANCE_CONFIG'] = str(config_path)



def main():
    try:
        config = os.environ.pop("TERMGRID_LAUNCH_CONFIG", None)
        if config:
            apply_config(config, os.environ)
        from backend.launcher import main as launch
        return launch()
    except (ImportError, OSError, ValueError) as exc:
        from backend.error_report import report
        log_dir = app_root() / "data"
        message = f"TermGrid launch failed ({config or 'no configuration file'}): {exc}"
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
