"""Read JSON with comments and patch values using their original source ranges."""

import json
import math
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path


class LayoutConfigError(ValueError):
    def __init__(self, path, line, column, message):
        self.path, self.line, self.column, self.message = path, line, column, message
        super().__init__(f"{path}:{line}:{column}: {message}")


@dataclass
class Node:
    value: object
    start: int
    end: int
    children: dict | list | None = None


@dataclass
class Entry:
    start: int
    node: Node
    comma: int | None = None


class Document:
    whitespace = re.compile(r"[ \t\r\n]+")
    decoder = json.JSONDecoder()

    def __init__(self, path, source=None):
        self.path = Path(path)
        try:
            self.source = self.path.read_bytes().decode("utf-8") if source is None else source
        except (OSError, UnicodeError) as exc:
            raise LayoutConfigError(self.path, 1, 1, str(exc)) from exc
        self.pos = int(self.source.startswith("\ufeff"))
        try:
            self.root = self.read_value()
            self.skip_trivia()
        except RecursionError as exc:
            raise self.error("configuration is nested too deeply", self.pos) from exc
        if self.pos != len(self.source):
            raise self.error("unexpected content after the root value", self.pos)

    def object_value(self) -> dict:
        value = self.root.value
        if not isinstance(value, dict):
            raise self.error("expected an object", self.root.start)
        return value

    def error(self, message, position):
        line = self.source.count("\n", 0, position) + 1
        column = position - self.source.rfind("\n", 0, position)
        if line == 1 and self.source.startswith("\ufeff"):
            column = max(1, column - 1)
        return LayoutConfigError(self.path, line, column, message)

    def skip_trivia(self):
        while self.pos < len(self.source):
            match = self.whitespace.match(self.source, self.pos)
            if match:
                self.pos = match.end()
            elif self.source.startswith("//", self.pos):
                end = self.source.find("\n", self.pos + 2)
                self.pos = len(self.source) if end < 0 else end + 1
            elif self.source.startswith("/*", self.pos):
                end = self.source.find("*/", self.pos + 2)
                if end < 0:
                    raise self.error("unclosed block comment", self.pos)
                self.pos = end + 2
            else:
                break

    def take(self, token):
        if self.source.startswith(token, self.pos):
            self.pos += len(token)
            return True
        return False

    def read_value(self):
        self.skip_trivia()
        start = self.pos
        if self.take("{"):
            return self.read_collection(start, object_value=True)
        if self.take("["):
            return self.read_collection(start, object_value=False)
        if self.source.startswith(("NaN", "Infinity", "-Infinity"), start):
            raise self.error("expected a JSON value", start)
        try:
            value, self.pos = self.decoder.raw_decode(self.source, start)
        except json.JSONDecodeError as exc:
            raise self.error(exc.msg, exc.pos) from exc
        except ValueError as exc:
            raise self.error("number outside supported range", start) from exc
        if isinstance(value, float) and not math.isfinite(value):
            raise self.error("number outside supported range", start)
        if isinstance(value, str) and re.search(r"[\ud800-\udfff]", value):
            raise self.error("unpaired Unicode surrogate", start)
        return Node(value, start, self.pos)

    def read_collection(self, start, *, object_value):
        children = {} if object_value else []
        end = "}" if object_value else "]"
        self.skip_trivia()
        while not self.take(end):
            entry_start = self.pos
            if isinstance(children, dict):
                if not self.source.startswith('"', self.pos):
                    raise self.error("expected a quoted property name", self.pos)
                key = self.read_value().value
                if not isinstance(key, str):
                    raise self.error("expected a quoted property name", entry_start)
                if key in children:
                    raise self.error(f"duplicate property {key!r}", entry_start)
                self.skip_trivia()
                if not self.take(":"):
                    raise self.error("expected ':' after property name", self.pos)
                entry = Entry(entry_start, self.read_value())
                children[key] = entry
            else:
                entry = Entry(entry_start, self.read_value())
                children.append(entry)
            self.skip_trivia()
            if self.take(end):
                break
            if not self.take(","):
                raise self.error(f"expected ',' or '{end}'", self.pos)
            entry.comma = self.pos - 1
            self.skip_trivia()
        value = ({key: entry.node.value for key, entry in children.items()} if isinstance(children, dict)
                 else [entry.node.value for entry in children])
        return Node(value, start, self.pos, children)


def child(node, key):
    """Find a field's node, or the parent range for a missing field."""
    if isinstance(node.children, dict) and key in node.children:
        return node.children[key].node
    return node


def identity(_, value):
    return type(value).__name__, json.dumps(value, ensure_ascii=False, sort_keys=True)


def patch(document, updated, *, array_identity=identity):
    """Edit only changed tokens. Keep comments and spacing around retained entries."""
    source = document.source
    newline = "\r\n" if "\r\n" in source else "\n"
    edits = []

    def dump(value):
        return json.dumps(value, ensure_ascii=False, allow_nan=False)

    def indentation(position):
        start = source.rfind("\n", 0, position) + 1
        line = source[start:position]
        return line[:len(line) - len(line.lstrip(" \t"))]

    def remove(entry):
        # Leave surrounding whitespace and comments in place.
        edits.append((entry.start, entry.node.end, ""))
        if entry.comma is not None:
            edits.append((entry.comma, entry.comma + 1, ""))

    def insert(parent, entries, values, *, anchor=None, last=None):
        closing = parent.end - 1
        multiline = "\n" in source[parent.start:closing]
        indent = indentation(anchor.start) if anchor else indentation(entries[0].start) if entries else (
            indentation(parent.start) + "  "
        )
        separator = "," + (newline + indent if multiline else " ")
        if anchor:
            edits.append((anchor.start, anchor.start, separator.join(values) + separator))
            return
        if last and last.comma is None:
            edits.append((last.node.end, last.node.end, ","))
        close_line = source.rfind("\n", parent.start, closing) + 1
        if multiline and close_line > parent.start and not source[close_line:closing].strip():
            edits.append((close_line, close_line, indent + separator.join(values) + newline))
        else:
            edits.append((closing, closing, " " + separator.join(values) + " "))

    def visit(node, value, field=None):
        original = node.children
        if isinstance(original, dict) and isinstance(value, dict):
            retained = []
            for key, entry in original.items():
                if key in value:
                    retained.append(entry)
                    visit(entry.node, value[key], key)
                else:
                    remove(entry)
            added = [f"{dump(key)}: {dump(item)}" for key, item in value.items() if key not in original]
            if added:
                insert(node, list(original.values()), added, last=retained[-1] if retained else None)
        elif isinstance(original, list) and isinstance(value, list):
            matcher = SequenceMatcher(a=[array_identity(field, entry.node.value) for entry in original],
                                      b=[array_identity(field, item) for item in value], autojunk=False)
            operations = matcher.get_opcodes()
            moved = {identity(field, entry.node.value): source[entry.node.start:entry.node.end]
                     for op, left, right, _, _ in operations if op != "equal" for entry in original[left:right]}
            last = None
            for op, left, right, first, stop in operations:
                if op == "equal":
                    for entry, item in zip(original[left:right], value[first:stop], strict=True):
                        visit(entry.node, item)
                        last = entry
                    continue
                for entry in original[left:right]:
                    remove(entry)
                if first != stop:
                    anchor = original[right] if right < len(original) else None
                    inserted = [moved.pop(identity(field, item), None) or dump(item) for item in value[first:stop]]
                    insert(node, original, inserted, anchor=anchor, last=last)
        elif type(value) is not type(node.value) or value != node.value:
            edits.append((node.start, node.end, dump(value)))

    visit(document.root, updated)
    # Same-offset insertions retain scheduling order (notably a separator before an append).
    chunks = []
    cursor = 0
    for start, end, replacement in sorted(edits, key=lambda edit: (edit[0], edit[1])):
        chunks.extend((source[cursor:start], replacement))
        cursor = end
    chunks.append(source[cursor:])
    return "".join(chunks)
