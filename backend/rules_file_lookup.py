"""Return a selected profile's aiChat rules path without starting TermGrid."""

import argparse
import os
import stat
import sys
from pathlib import Path

from backend.jsonc import Document
from backend.layout_config import Field, reject_legacy_rules_file
from backend.paths import app_root, select_layout


def lookup_rules_file(layout: Path) -> Path | None:
    document = Document(layout)
    reject_legacy_rules_file(Field(document, document.root).members())

    return readable_rules_file(layout.with_name("rules.txt"))


def readable_rules_file(path: Path) -> Path | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(info.st_mode):
        info = path.stat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"{path}: expected a regular rules file")

    # Check read access without consuming contents. aiChat validates them on startup.
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError(f"{path}: expected a regular rules file")
    finally:
        os.close(fd)
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, help="TermGrid layout to read")
    parser.add_argument("--output", type=Path, help="write the result to this file instead of stdout")
    args = parser.parse_args(argv)

    try:
        root = app_root()
        path = select_layout(root, args.config)
        result = str(lookup_rules_file(path) or "")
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
