"""Load the app's shared defaults without consulting user data directories."""
import os
from pathlib import Path

from backend.jsonc import Document
from backend.paths import app_root, bundled_config_path, configured_profile


def load_defaults(root=None):
    path = bundled_config_path(Path(root) if root is not None else app_root(), 'default-configs')
    try:
        document = Document(path)
        value = document.root.value
        if not isinstance(value, dict):
            raise document.error('expected an object', document.root.start)
        for key in ('profiles', 'settings'):
            if not isinstance(value.get(key), dict):
                node = document.root.children.get(key)
                raise document.error(f'{key} must be an object', (node or document.root).start)
        return value
    except (OSError, ValueError) as exc:
        raise ValueError(f'Could not load default configuration {path.resolve()}: {exc}') from exc


def profile_defaults(profile):
    try:
        return load_defaults()['profiles'][profile]
    except (KeyError, TypeError) as exc:
        raise ValueError(f'Missing shared defaults for profile {profile!r}') from exc


def configured_port():
    override = os.environ.get('TERMGRID_PORT')
    port = int(override) if override is not None else profile_defaults(configured_profile())['port']
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('TermGrid port must be between 1 and 65535')
    return port


def resolve_app_path(value, root=None):
    if value == '${APP}' or value.startswith('${APP}/'):
        return str((Path(root or app_root()) / value[len('${APP}'):].lstrip('/')).resolve())
    return value
