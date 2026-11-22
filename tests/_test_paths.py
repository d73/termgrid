"""Shared paths for isolated tests, including worktrees under the workspace Temp directory."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
default_temp = ROOT.parent if ROOT.parent.name.lower() == "temp" else ROOT.parent / "Temp"
TEMP = Path(os.environ.get("TERMGRID_TEST_TEMP") or default_temp)
TEMP.mkdir(parents=True, exist_ok=True)
