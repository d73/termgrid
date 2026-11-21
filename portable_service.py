"""Entry point for the hidden service and its owned-instance controls."""

import sys

if len(sys.argv) > 1 and sys.argv[1] == "--control":
    from termgrid.control import main

    sys.argv = sys.argv[1:]
    raise SystemExit(main())

from termgrid.service import main

main()
