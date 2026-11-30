"""Entry point for the hidden service and its owned-instance controls."""

import sys

if sys.argv[1:] == ["--validate"]:
    from backend.launch_entry import main

    raise SystemExit(main(["--validate"]))

if len(sys.argv) > 1 and sys.argv[1] == "--elevated-helper":
    from backend.elevated_helper import main
    main(sys.argv[2:])
    raise SystemExit(0)

if len(sys.argv) > 1 and sys.argv[1] == "--control":
    from backend.control import main

    sys.argv = sys.argv[1:]
    raise SystemExit(main())

from backend.service import main

main()
