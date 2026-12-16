"""Parse authored variable tokens without interpreting inserted text."""

import os
import re


IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
TOKEN_START = re.compile(r"\$\$?\{")
DEFER_PANE_VALUE = object()


class EnvironmentText(str):
    """Carry environment provenance through bindings without changing the string value."""


def environment(values=None):
    values = dict(os.environ if values is None else values)
    return {key.upper(): value for key, value in values.items()} if os.name == "nt" else values


def tokens(text, error):
    """Yield literal prefixes and either a variable name or its escaped spelling."""
    offset = 0
    while match := TOKEN_START.search(text, offset):
        end = text.find("}", match.end())
        key = text[match.end():end] if end != -1 else ""
        if not key or "{" in key or any(ord(char) < 32 for char in key):
            raise error("invalid variable syntax")
        yield text[offset:match.start()], key, match.group() == "$${"
        offset = end + 1
    yield text[offset:], None, False


def expand(text, resolve, error):
    parts = []
    deferred = False
    from_environment = False
    for literal, key, escaped in tokens(text, error):
        parts.append(literal)
        if key is None:
            break
        if escaped:
            parts.append("${" + key + "}")
        else:
            value = resolve(key)
            if value is DEFER_PANE_VALUE:
                deferred = True
            else:
                from_environment |= isinstance(value, EnvironmentText)
                parts.append(value)
    if deferred:
        return text, True
    value = "".join(parts)
    return (EnvironmentText(value) if from_environment else value), False


def external_variable(key, root, environ, error):
    if key == "APP":
        return str(root)
    if key in {"name", "scratch"}:
        raise error(f"${{{key}}} is only available in a pane recipe")
    env_key = key.upper() if os.name == "nt" else key
    if env_key in environ:
        return EnvironmentText(environ[env_key])
    if not IDENTIFIER.fullmatch(key):
        raise error("invalid variable syntax")
    raise error(f"unknown variable {key!r}")
