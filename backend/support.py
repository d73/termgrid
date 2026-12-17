"""Print aggregate support data locally. Never export records, paths or terminal output."""

import json
import sys
from collections import Counter

from backend.diagnostics import EVENT_FIELDS, LOG_LIMIT, LOG_NAME, build_version
from backend.paths import app_root, logs_dir


def summary(root):
    counts = Counter()
    skipped = 0
    logs = logs_dir(root)
    if logs.is_dir() and logs.resolve() == logs:
        for path in logs.glob(f"*/{LOG_NAME}"):
            try:
                if not path.is_file() or path.resolve() != path:
                    skipped += 1
                    continue
                with path.open("rb") as stream:
                    lines = stream.read(LOG_LIMIT).splitlines()
            except OSError:
                skipped += 1
                continue
            for line in lines:
                try:
                    event = json.loads(line)["event"]
                    if event in EVENT_FIELDS:
                        counts[event] += 1
                except (KeyError, ValueError, TypeError, RecursionError):
                    skipped += 1
    return {"version": build_version(root), "python": list(sys.version_info[:3]),
            "events": dict(counts), "skipped": skipped}


if __name__ == "__main__":
    print(json.dumps(summary(app_root()), indent=2))
