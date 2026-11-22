"""Dispatch the frozen windowed launcher and its hidden service child."""

import sys

if len(sys.argv) == 2 and sys.argv[1] == "--service":
    from termgrid.service import main
else:
    from termgrid.launch_entry import main

raise SystemExit(main())
