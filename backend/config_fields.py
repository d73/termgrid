"""Source-aware JSONC fields, validation and variable bindings shared by layouts and catalogs."""

import os
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from backend.config_expansion import (
    DEFER_PANE_VALUE,
    IDENTIFIER,
    EnvironmentText,
    expand,
    external_variable,
    tokens,
)
from backend.jsonc import Document, Node, child

ID = re.compile(r"[A-Za-z0-9_-]{1,48}\Z")


@dataclass(frozen=True)
class Field:
    document: Document
    node: Node
    trail: tuple = field(default=(), kw_only=True)

    @property
    def value(self):
        return self.node.value

    def at(self, key):
        return Field(self.document, child(self.node, key), trail=(*self.trail, key))

    def error(self, message):
        if self.trail:
            message = ".".join(map(str, self.trail)) + ": " + message
        return self.document.error(message, self.node.start)

    @property
    def deferred(self):
        return isinstance(self.node, ExpandedString) and self.node.deferred

    def describe(self, value):
        return "(expanded environment value)" if isinstance(self.value, EnvironmentText) else str(value)

    def members(self):
        if not isinstance(self.value, dict) or not isinstance(self.node.children, dict):
            raise self.error("expected an object")
        return {key: self.at(key) for key in self.node.children}

    def elements(self):
        if not isinstance(self.value, list) or not isinstance(self.node.children, list):
            raise self.error("expected an array")
        return [Field(self.document, entry.node, trail=(*self.trail, index))
                for index, entry in enumerate(self.node.children)]

    def text(self, *, allow_empty=False, multiline=False):
        value = self.value
        if not isinstance(value, str) or (not allow_empty and not value.strip()):
            raise self.error("expected text" if allow_empty else "expected nonempty text")
        if "\0" in value or (not multiline and any(ord(char) < 32 for char in value)):
            raise self.error("text contains a control character")
        return value


@dataclass
class ExpandedString(Node):
    deferred: bool = False


def resolve_field(location, lookup):
    """Resolve value nodes while keeping their authored source ranges and literal keys."""
    value = location.value
    if isinstance(value, str):
        if "${" not in value:
            return location
        value, deferred = expand(value, lambda key: lookup(key, location), location.error)
        return replace(location, node=ExpandedString(value, location.node.start, location.node.end, deferred=deferred))
    if isinstance(value, dict):
        fields = {key: resolve_field(item, lookup) for key, item in location.members().items()}
        children = {key: replace(entry, node=fields[key].node) for key, entry in location.node.children.items()}
        value = {key: item.value for key, item in fields.items()}
    elif isinstance(value, list):
        fields = [resolve_field(item, lookup) for item in location.elements()]
        children = [replace(entry, node=item.node) for entry, item in zip(location.node.children, fields, strict=True)]
        value = [item.value for item in fields]
    else:
        return location
    return Field(location.document, replace(location.node, value=value, children=children), trail=location.trail)


def section_members(fields, section):
    return fields[section].members() if section in fields else {}


def variable_references(location, *, skip=None):
    if skip is not None and skip(location.trail):
        return
    value = location.value
    if isinstance(value, str):
        yield from (key for _, key, escaped in tokens(value, location.error) if key is not None and not escaped)
    elif isinstance(value, dict):
        for item in location.members().values():
            yield from variable_references(item, skip=skip)
    elif isinstance(value, list):
        for item in location.elements():
            yield from variable_references(item, skip=skip)


def check_setting_names(fields):
    for key, location in fields.items():
        if not IDENTIFIER.fullmatch(key):
            raise location.error(f"invalid setting name {key!r}")


class Settings(dict):
    """Remember direct lookups across reloads, without registering keys during bulk copies."""

    _reads: dict[str, set[str]] = {}

    def __init__(self, values, scope):
        super().__init__(values)
        self.scope = scope
        self._reads.setdefault(scope, set())

    def __contains__(self, key):
        present = super().__contains__(key)
        if present:
            self._reads[self.scope].add(key)
        return present

    def __getitem__(self, key):
        value = super().__getitem__(key)
        self._reads[self.scope].add(key)
        return value

    def get(self, key, default=None):
        try:
            return self[key]
        except KeyError:
            return default

    def unread_keys(self):
        return self.keys() - self._reads[self.scope]


def check_keys(fields, allowed):
    for key, location in fields.items():
        if key not in allowed:
            raise location.error(f"unknown field {key!r}")


def require(fields, key, parent):
    if key not in fields:
        raise parent.error(f"missing required field {key!r}")
    return fields[key]


def optional[T, D](fields: dict[str, Field], key: str, expected_type: type[T], default: D, *, error: str) -> T | D:
    """Read a present field with a located type error, or return its default."""
    location = fields.get(key)
    if location is None:
        return default
    value = location.value
    if not isinstance(value, expected_type) or (expected_type is int and type(value) is bool):
        raise location.error(error)
    return value


def scratch_directory(root, name):
    """The shared scratch folder for a pane: Temp/Scratch/<name> beside the application directory."""
    return Path(root).parent / "Temp" / "Scratch" / name


def make_id(name, category):
    if category == "pane" and ID.fullmatch(name):
        return name
    return f"{category}-{uuid5(NAMESPACE_URL, f'termgrid:{category}:{name}').hex}"


def validate_id(location):
    value = location.text()
    if not ID.fullmatch(value):
        raise location.error("ID must contain 1–48 letters, digits, underscores or hyphens")
    return value


class Bindings:
    def __init__(self, root, environ, variables):
        self.root, self.environ, self.variables = root, environ, variables
        self.values = {}

    def lookup(self, key, location, name=None, *, job_title=None, pane_location=None, stack=()):
        if key == "name" and name is not None:
            return name
        if key == "job_title" and job_title is not None:
            return job_title
        if key == "scratch" and name is not None:
            if name is DEFER_PANE_VALUE:
                return DEFER_PANE_VALUE
            path = str(scratch_directory(self.root, name))
            return EnvironmentText(path) if isinstance(name, EnvironmentText) else path
        if key not in {"APP", "name", "scratch"} and key in self.variables:
            if key in stack:
                raise location.error(f"circular variable reference: {' → '.join((*stack, key))}")
            if key not in self.values:
                variable = self.variables[key]
                variable.text()
                self.values[key] = resolve_field(
                    variable, lambda dependency, field: self.lookup(dependency, field, stack=(*stack, key)),
                ).value
            return self.values[key]
        if key == "job_title" and name is not None:
            env_key = key.upper() if os.name == "nt" else key
            if env_key not in self.environ:
                if name is DEFER_PANE_VALUE:
                    return DEFER_PANE_VALUE
                if pane_location is not None:
                    origin = location.error("")
                    pane_name = "expanded environment value" if isinstance(name, EnvironmentText) else repr(name)
                    raise pane_location.error(
                        f"no binding for ${{job_title}} in this pane ({pane_name}); referenced at "
                        f"{origin.path}:{origin.line}:{origin.column}"
                    )
        return external_variable(key, self.root, self.environ, location.error)

    def resolve(self, location, name=None, *, job_title=None, pane_location=None, scratch_name=None):
        return resolve_field(location, lambda key, field: self.lookup(
            key, field, scratch_name if key == "scratch" and scratch_name else name,
            job_title=job_title, pane_location=pane_location,
        ))
