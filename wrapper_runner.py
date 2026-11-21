"""Run the connected agentchattr wrapper with the bundle's Python runtime."""

import runpy
import sys
from pathlib import Path

wrapper = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(wrapper.parent))
sys.argv = sys.argv[1:]
runpy.run_path(str(wrapper), run_name="__main__")
