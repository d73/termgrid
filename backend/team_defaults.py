"""Read only the display defaults used by the team roster, without launching agents."""

import json
import re
import tomllib
from pathlib import Path

_EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra")
_SUFFIX = re.compile(r"(?: \(|-)(" + "|".join(_EFFORTS) + r")\)?$", re.I)


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _read(path):
    try:
        with path.open("rb") as stream:
            data = stream.read(1024 * 1024 + 1)
        if len(data) > 1024 * 1024:
            return {}
        parse = tomllib.loads if path.suffix == ".toml" else json.loads
        return _mapping(parse(data.decode("utf-8-sig")))
    except (OSError, ValueError, RecursionError, OverflowError):
        return {}


def _defaults(model, effort):
    result = {}
    if isinstance(model, str) and 0 < len(model) <= 128 and model.isprintable() and model.strip():
        result["model"] = model.strip()
    if isinstance(effort, str) and effort.lower() in _EFFORTS:
        result["effort"] = effort.lower()
    return result


def provider_defaults(home=None):
    home = home or Path.home()
    codex = _read(home / ".codex/config.toml")
    profile = codex.get("profile")
    if isinstance(profile, str):
        codex.update(_mapping(_mapping(codex.get("profiles")).get(profile)))

    claude = _read(home / ".claude/settings.json")
    model = claude.get("model")
    settings = _mapping(claude.get("modelSettings"))
    selected = _mapping(settings.get(model)) if isinstance(model, str) else {}

    agy = _read(home / ".gemini/antigravity-cli/settings.json")
    gemini = agy.get("model")
    effort = agy.get("effort")
    if isinstance(gemini, str) and (match := _SUFFIX.search(gemini)):
        gemini, effort = gemini[:match.start()], match[1]
    return {
        "codex": _defaults(codex.get("model"), codex.get("model_reasoning_effort")),
        "claude": _defaults(model, selected.get("effortLevel", claude.get("effortLevel"))),
        "agy": _defaults(gemini, effort),
    }
