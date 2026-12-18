"""Shared Team Builder suggestions, independent of team revisions and drafts."""

import json
import time
from contextlib import closing

from backend.instance_lock import InstanceBusy, InstanceLock
from backend.pane_workspace import WORKER_TITLE_ALIAS, valid_role_stem
from backend.state_io import write_text

FILE = "team-job-titles.json"


def valid_title(value):
    return isinstance(value, str) and valid_role_stem(value) and not WORKER_TITLE_ALIAS.fullmatch(value.title())


def known_titles(data):
    try:
        titles = json.loads((data / FILE).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return []
    return [t for t in titles if valid_title(t)] if isinstance(titles, list) else []


def remember_titles(data, titles):
    if not isinstance(titles, list) or not 1 <= len(titles) <= 32 or not all(map(valid_title, titles)):
        raise ValueError("Enter valid job titles for up to 32 members.")
    data.mkdir(parents=True, exist_ok=True)
    # Two builder windows can commit fields at the same time.
    deadline = time.monotonic() + 1
    while True:
        try:
            lock = InstanceLock(data / ".team-job-titles.lock")
            break
        except InstanceBusy:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.02)
    with closing(lock):
        current = known_titles(data)
        merged = sorted(set(current).union(titles), key=lambda t: (t.casefold(), t))
        if merged != current:
            write_text(data / FILE, json.dumps(merged))
        return merged
