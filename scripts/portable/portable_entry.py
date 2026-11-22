"""Dispatch the frozen windowed launcher and its hidden service child."""

import sys

if len(sys.argv) == 2 and sys.argv[1] == "--service":
    from backend.service import main
else:
    from backend.launch_entry import main

raise SystemExit(main())
