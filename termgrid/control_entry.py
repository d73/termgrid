"""Apply a profile configuration before loading the control command."""
import os
import sys

from termgrid.launch_entry import apply_config


def main():
    if len(sys.argv) < 3:
        print("Use control_entry CONFIG start|stop [--force]", file=sys.stderr)
        return 1
    try:
        apply_config(sys.argv[1], os.environ)
    except (OSError, ValueError) as exc:
        print(f"TermGrid configuration failed: {exc}", file=sys.stderr)
        return 1
    del sys.argv[1]
    from termgrid.control import main as control
    return control()


if __name__ == "__main__":
    sys.exit(main())
