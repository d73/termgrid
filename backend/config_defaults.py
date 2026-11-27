"""Load the app's shared defaults without consulting user data directories."""
import json
import os
from pathlib import Path

from backend.paths import app_root


def load_defaults():
    path = app_root() / 'default-configs.json'
    try:
        with path.open(encoding='utf-8-sig') as stream:
            value = json.load(stream)
        if not isinstance(value, dict):
            raise ValueError('expected a JSON object')
        for key in ('settings', 'shells', 'installed_agents'):
            if not isinstance(value.get(key), dict):
                raise ValueError(f'{key} must be an object')
        for name in ('cmd', 'powershell'):
            shell = value['shells'].get(name)
            if (not isinstance(shell, dict) or not isinstance(shell.get('executable'), str)
                    or not isinstance(shell.get('args'), (str, list))):
                raise ValueError(f'invalid {name} shell defaults')
        for name in ('claude', 'antigravity', 'codex'):
            agent = value['installed_agents'].get(name)
            if (not isinstance(agent, dict) or not isinstance(agent.get('executable'), str)
                    or not isinstance(agent.get('args'), (str, list))):
                raise ValueError(f'invalid {name} installed-agent defaults')
        return value
    except (OSError, ValueError) as exc:
        raise ValueError(f'Could not load default configuration {path.resolve()}: {exc}') from exc


def profile_defaults(profile):
    if profile not in ('generic', 'ai'):
        raise ValueError(f'Invalid profile: {profile!r}')
    try:
        return load_defaults()['profiles'][profile]
    except (KeyError, TypeError) as exc:
        raise ValueError(f'Missing defaults for profile {profile!r} in default-configs.json') from exc


def configured_port():
    override = os.environ.get('TERMGRID_PORT')
    port = int(override) if override is not None else profile_defaults(os.environ.get('TERMGRID_PROFILE', 'ai'))['port']
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('TermGrid port must be between 1 and 65535')
    return port


def resolve_app_path(value, root=None):
    if value == '${APP}' or value.startswith('${APP}/'):
        return str((Path(root or app_root()) / value[len('${APP}'):].lstrip('/')).resolve())
    return value
