"""Load the app's shared defaults without consulting user data directories."""
import json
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
    path = app_root() / f'{profile}.json'
    try:
        value = json.loads(path.read_text(encoding='utf-8-sig'))
        return {'port': value['port'], 'data_dir': value['data_dir']}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(f'Could not load profile configuration {path.resolve()}: {exc}') from exc


def resolve_app_path(value, root=None):
    if value == '${APP}' or value.startswith('${APP}/'):
        return str((Path(root or app_root()) / value[len('${APP}'):].lstrip('/')).resolve())
    return value
