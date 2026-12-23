"""Validate a selected layout and catalog before starting an application process."""

import argparse
import os
from contextlib import closing
import sys
from pathlib import Path

from backend.error_report import MAX_ERROR_LINE, format_error
from backend.paths import app_root, runtime_log_path, select_layout
from backend.startup_hook import reject_recursive_launch


def apply_config(path, env):
    from backend.layout_config import load_layout
    from backend.team_activation import validate_profile

    layout = load_layout(path, root=app_root(), environ=env, allow_missing_workspaces=True)
    validate_profile(app_root(), layout)
    env.update({
        "TERMGRID_PROFILE": layout.profile,
        "TERMGRID_DATA_DIR": str(layout.data_dir),
        "TERMGRID_KEEP_RUNNING_WITHOUT_BROWSER": "1" if layout.keep_running_without_browser else "0",
        "TERMGRID_INSTANCE_CONFIG": str(layout.path),
    })
    if layout.port is None:
        env.pop("TERMGRID_PORT", None)
    else:
        env["TERMGRID_PORT"] = str(layout.port)
    return layout


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--config", help="layout to select")
    mode.add_argument("--team-builder", action="store_true", help="open only the team builder")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--validate", action="store_true", help="validate without starting TermGrid")
    action.add_argument("--prepare-workspaces", action="store_true",
                        help="validate and create named pane workspaces without starting TermGrid")
    action.add_argument("--sync-instructions", action="store_true",
                        help="prepare and update managed pane instructions without starting TermGrid")
    action.add_argument("--check-instructions", action="store_true",
                        help="report managed pane instruction drift without writing or starting TermGrid")
    args = parser.parse_args(argv)
    instruction_mode = args.sync_instructions or args.check_instructions
    if instruction_mode and not args.config:
        parser.error("instruction sync and check require an explicit --config")
    root = app_root()
    selected = args.config or os.environ.pop("TERMGRID_LAUNCH_CONFIG", None)
    base = None if args.config else os.environ.pop("TERMGRID_CONFIG_CALLER_DIR", None)
    builder = args.team_builder or os.environ.pop("TERMGRID_TEAM_BUILDER", None) == "1"
    if builder and (selected or instruction_mode or args.prepare_workspaces):
        parser.error("team builder cannot be combined with layout options")
    config = None
    try:
        if builder:
            if args.validate:
                return 0  # First-run setup may not have installed the web dependencies yet.
            reject_recursive_launch()
            from backend.team_builder import launch_builder

            return launch_builder(root)

        config = select_layout(root, selected, base=base)
        if instruction_mode:
            from backend.instruction_sync import sync_instructions

            return sync_instructions(config, root, check=args.check_instructions)
        if args.prepare_workspaces:
            if not args.config:
                raise ValueError("--prepare-workspaces requires an explicit --config")
            from backend.layout_config import load_layout

            load_layout(config, root=root, prepare_workspaces=True)
            return 0
        if not args.validate:
            reject_recursive_launch()
            if config == root / "config/dtu.jsonc":
                from backend.instance_lock import InstanceLock, locked, workspace_lock_path
                from backend.launcher import main as launch

                # Serialize selection until the child service owns its lifetime lock.
                gate = workspace_lock_path(root).with_suffix(".launch")
                gate.parent.mkdir(parents=True, exist_ok=True)
                with closing(InstanceLock.wait(gate, 30)):
                    slot = 1
                    while locked(workspace_lock_path(root, str(slot))):
                        slot += 1
                    os.environ["DTU_HOME_SLOT"] = str(slot)
                    return launch(apply_config(config, os.environ))
        layout = apply_config(config, os.environ)
        if args.validate:
            return 0
        from backend.launcher import main as launch
        return launch(layout)
    except (ImportError, OSError, ValueError, RuntimeError) as exc:
        path = config or selected
        if path is None:
            message = format_error("TermGrid configuration failed:", exc)
        else:
            headline = f"TermGrid configuration failed ({path}):"
            if len(headline) <= MAX_ERROR_LINE:
                message = format_error(headline, exc)
            else:
                message = format_error("TermGrid configuration failed:", f"Layout: {path}", exc)
        if args.validate or args.prepare_workspaces or instruction_mode:
            error_file = None if instruction_mode else os.environ.get("TERMGRID_VALIDATION_FILE")
            if error_file:
                try:
                    Path(error_file).write_text(message, encoding="utf-16")
                except OSError as log_error:
                    message = format_error(message, f"Could not write validation diagnostics: {log_error}")
            if sys.stderr:
                print(message, file=sys.stderr, flush=True)
            return 1
        from backend.error_report import report

        log_path = runtime_log_path(root, "launcher.log")
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with log_path.open("a", encoding="utf-8") as log:
                print(message, file=log)
        except OSError as log_error:
            message = format_error(message, f"Could not write {log_path}: {log_error}")
        report(message)
        return 1


if __name__ == "__main__":
    sys.exit(main())
