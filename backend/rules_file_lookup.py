"""Return a selected profile's dChatroom rules path without starting TermGrid."""

import argparse
import sys
from pathlib import Path

from backend.layout_config import lookup_dchatroom_rules_file
from backend.paths import app_root, select_layout


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, help="TermGrid layout to read")
    parser.add_argument("--output", type=Path, help="write the result to this file instead of stdout")
    args = parser.parse_args(argv)

    try:
        root = app_root()
        path = select_layout(root, args.config)
        result = str(lookup_dchatroom_rules_file(path, root) or "")
        if args.output is None:
            print(result, end="")
        else:
            args.output.write_text(result, encoding="utf-8")
    except (OSError, ValueError, RuntimeError) as exc:
        if args.output is not None:
            try:
                args.output.write_text(str(exc), encoding="utf-8")
            except OSError:
                pass
        if sys.stderr is not None:
            print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
