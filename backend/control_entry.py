"""Forward the batch wrapper's selected layout to the control command."""
import sys


def main():
    if len(sys.argv) < 3:
        print("Use control_entry CONFIG start|stop|status|restart [--force]", file=sys.stderr)
        return 1
    from backend.control import main as control

    return control([*sys.argv[2:], "--config", sys.argv[1]])


if __name__ == "__main__":
    sys.exit(main())
