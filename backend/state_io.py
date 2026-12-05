"""Atomically write text files."""
import os
import tempfile


def write_text(path, text, *, before_replace=None):
    write_bytes(path, text.encode("utf-8"), before_replace=before_replace)


def write_bytes(path, content, *, before_replace=None, replace=True):
    name = None
    try:
        with tempfile.NamedTemporaryFile('wb', dir=path.parent, delete=False) as stream:
            name = stream.name
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        if before_replace is not None:
            before_replace()
        if replace:
            os.replace(name, path)
        elif os.name == "nt":
            os.rename(name, path)  # On Windows this fails if path already exists.
        else:
            os.link(name, path)
    finally:
        if name and os.path.exists(name):
            os.unlink(name)
