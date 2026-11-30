"""Validate a selected layout and catalog before starting an application process."""

import argparse
import os
import sys
from pathlib import Path

from backend.error_report import MAX_ERROR_LINE, format_error
from backend.paths import app_root, configured_layout_path


def apply_config(path, env):
    from backend.layout_config import load_layout

    layout = load_layout(path, root=app_root(), environ=env)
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
    parser.add_argument("--config", type=Path, help="layout to select")
    parser.add_argument("--validate", action="store_true", help="validate without starting TermGrid")
    args = parser.parse_args(argv)
    config = args.config or os.environ.pop("TERMGRID_LAUNCH_CONFIG", None) or configured_layout_path()
    try:
        layout = apply_config(config, os.environ)
        if args.validate:
            return 0
        from backend.launcher import main as launch
        return launch(layout)
    except (ImportError, OSError, ValueError) as exc:
        path = Path(config).resolve()
        headline = f"TermGrid configuration failed ({path}):"
        if len(headline) <= MAX_ERROR_LINE:
            message = format_error(headline, exc)
        else:
            message = format_error("TermGrid configuration failed:", f"Layout: {path}", exc)
        if args.validate:
            error_file = os.environ.get("TERMGRID_VALIDATION_FILE")
            if error_file:
                try:
                    Path(error_file).write_text(message, encoding="utf-16")
                except OSError as log_error:
                    message = format_error(message, f"Could not write validation diagnostics: {log_error}")
            if sys.stderr:
                print(message, file=sys.stderr, flush=True)
            return 1
        from backend.error_report import report

        log_dir = app_root() / "data"
        try:
            log_dir.mkdir(exist_ok=True)
            with (log_dir / "launcher.log").open("a", encoding="utf-8") as log:
                print(message, file=log)
        except OSError as log_error:
            message = format_error(message, f"Could not write {log_dir / 'launcher.log'}: {log_error}")
        report(message)
        return 1


if __name__ == "__main__":
    sys.exit(main())
