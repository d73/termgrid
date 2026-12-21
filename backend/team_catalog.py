"""Generated, machine-local Team Builder catalog. Never store raw ACP replies."""

import json
import logging
import re
import subprocess
import time
from contextlib import closing
from pathlib import Path

from backend.instance_lock import InstanceBusy, InstanceLock
from backend.jsonc import Document
from backend.state_io import write_text
from backend.team_defaults import _mapping, _read, provider_defaults
from backend.team_providers import PROVIDERS

log = logging.getLogger(__name__)


def _ids(values):
    return list(dict.fromkeys(v.strip() for v in values if isinstance(v, str)
                             and v.isprintable() and 0 < len(v.strip()) <= 128
                             and not v.strip().startswith("-")))[:256]


def _provider_models(ai, values):
    ids = _ids(values)
    if ai == "agy":
        return [model for model in ids if re.match(r"^gemini(?:[- ._]|$)", model, re.I)]
    return ids


def _items(values):
    return [v for v in values if isinstance(v, dict)] if isinstance(values, list) else []


def acp_models(reply):
    def choices(options):
        for item in _items(options):
            yield item.get("value")
            for child in _items(item.get("options")):
                yield child.get("value")

    models = _mapping(reply.get("models"))
    ids = [m.get("modelId") for m in _items(models.get("availableModels"))]
    for opt in _items(reply.get("configOptions")):
        if opt.get("category") == "model" or opt.get("id") == "model":
            ids.extend(choices(opt.get("options")))
            ids.append(opt.get("currentValue"))
    return _ids([*ids, models.get("currentModelId")])


def _update(root, change):
    path = root / "config" / "team-providers.jsonc"
    catalog = {}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + 2
        while True:
            try:
                lock = InstanceLock(path.with_suffix(".lock"), record_owner=False)
                break
            except InstanceBusy:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(.02)
        with closing(lock):
            if path.exists():
                catalog = Document(path).object_value()
            updated = change(catalog)
            if updated != catalog:
                write_text(path, json.dumps(updated, indent=2, ensure_ascii=False) + "\n")
            return updated
    except (OSError, ValueError, InstanceBusy):
        log.warning("Could not update Team Builder provider catalog")
        return change(catalog)


def remember_acp(root, provider, models):
    def record(catalog):
        entry = _mapping(catalog.get(provider))
        ids = _provider_models(provider, models or entry.get("models", []))
        return {**catalog, provider: {**entry, "acp": True, "models": ids}}

    _update(root, record)


def _agy_models():
    exe = PROVIDERS["agy"].executable(exe_only=True)
    if exe:
        try:
            result = subprocess.run([exe, "models"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, timeout=10, check=True, encoding="utf-8",
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            return [line.split("\t")[0] for line in result.stdout.splitlines() if "\t" in line]
        except (OSError, UnicodeError, subprocess.SubprocessError):
            pass
    return []


def discover(root, installed, *, refresh=False, home=None):
    home = home or Path.home()
    defaults = provider_defaults(home)
    cache = _read(home / ".codex/models_cache.json")
    settings = _read(home / ".claude/settings.json")
    local = {
        "codex": [m.get("slug") for m in _items(cache.get("models")) if m.get("visibility") == "list"],
        "claude": list(_mapping(settings.get("modelSettings"))),
        "agy": _agy_models() if refresh and installed.get("agy") else [],
    }

    def merge(catalog):
        result = {}
        for ai, present in installed.items():
            old = _mapping(catalog.get(ai))
            if present or old.get("acp"):
                previous = old.get("models")
                models = previous if isinstance(previous, list) else []
                fresh = _ids(local.get(ai, []))
                if fresh and not old.get("acp"):
                    models = fresh
                result[ai] = {"acp": bool(old.get("acp")), "models": _provider_models(ai, [
                    *models, *fresh, defaults.get(ai, {}).get("model")
                ])}
        return result

    catalog = _update(root, merge)
    return {**installed, "defaults": defaults, "catalog": catalog}
