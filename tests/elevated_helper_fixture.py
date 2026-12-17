"""Test-only same-integrity helper: exercises the bridge without triggering UAC."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, sys.argv[2])
from backend import elevated_helper

elevated_helper.require_elevation = lambda: None
address = sys.argv[1]
bootstrap = str(Path(__file__).resolve().parent.parent / 'backend' / 'pane_bootstrap.py')
elevated_helper.run(address, sys.argv[3], sys.executable, bootstrap, sys.argv[2])
