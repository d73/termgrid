"""Atomically write JSON state files."""
import json
import os
import tempfile


def write_state(path, value):
    write_text(path, json.dumps(value, indent=2))


def write_text(path, text, *, before_replace=None):
    name = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', newline='', dir=path.parent, delete=False) as stream:
            name = stream.name
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        if before_replace is not None:
            before_replace()
        os.replace(name, path)
    finally:
        if name and os.path.exists(name):
            os.unlink(name)
