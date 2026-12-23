"""Warm shared aiChat files without opening a team or running its scripts."""

import re
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def preload_interface():
    # The eventual team origin is unknown. The OS file cache is shared across ports.
    static = Path(__file__).resolve().parents[2] / "aiChat" / "static"
    try:
        page = (static / "index.html").read_text("utf-8")
    except OSError:
        return 0
    loaded = 0
    assets = re.findall(r'''(?:src|href)=["']/static/([\w/-]+\.(?:js|css))(?=[?"'])''', page)
    for name in dict.fromkeys(assets):
        try:
            path = (static / name).resolve()
            if path.is_relative_to(static):
                path.read_bytes()
                loaded += 1
        except OSError:
            continue
    return loaded
