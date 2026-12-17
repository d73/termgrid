"""Load the app's shared defaults without consulting user data directories."""
from pathlib import Path

from backend.jsonc import Document
from backend.paths import app_root, checked_shared_defaults_path, shared_defaults_path


def load_defaults_document(root=None):
    root = Path(root).resolve() if root is not None else app_root()
    path = shared_defaults_path(root)
    try:
        document = Document(checked_shared_defaults_path(root))
        value = document.object_value()
        fields = document.root.children
        if not isinstance(fields, dict):
            raise document.error('expected an object', document.root.start)
        for key in ('min_port', 'max_port'):
            node = fields[key].node if key in fields else document.root
            port = value.get(key)
            if type(port) is not int or not 1024 <= port <= 65535:
                raise document.error(f'{key} must be an integer between 1024 and 65535', node.start)
        if value['min_port'] > value['max_port']:
            raise document.error('max_port must be at least min_port', fields['max_port'].node.start)
        if not isinstance(value.get('settings'), dict):
            node = fields['settings'].node if 'settings' in fields else document.root
            raise document.error('settings must be an object', node.start)
    except (OSError, ValueError) as exc:
        raise ValueError(f'Could not load default configuration {path}: {exc}') from exc
    if 'extends' in fields:
        raise document.error('extends is not allowed in config/default.template.jsonc', fields['extends'].node.start)
    return document


def load_defaults(root=None):
    return load_defaults_document(root).object_value()
