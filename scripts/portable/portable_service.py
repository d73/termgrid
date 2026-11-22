"""Entry point for the hidden service and its owned-instance controls."""

import sys
import os

if len(sys.argv) > 1 and sys.argv[1] == "--control":
    config = os.environ.pop("TERMGRID_LAUNCH_CONFIG", None)
    if config:
        from termgrid.launch_entry import apply_config
        try:
            apply_config(config, os.environ)
        except (OSError, ValueError) as exc:
            print(f"TermGrid configuration failed: {exc}", file=sys.stderr)
            raise SystemExit(1)
    from termgrid.control import main

    sys.argv = sys.argv[1:]
    raise SystemExit(main())

from termgrid.service import main

main()
