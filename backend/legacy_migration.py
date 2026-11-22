"""Retire the old dedicated launcher without discarding ordinary panes."""
import json
import uuid
from pathlib import Path

from backend.instance_config import auto_tile
from backend.worker_setup import _write


def migrate(data, profile):
    data = Path(data)
    pane_path, settings_path = data / 'panes.json', data / 'settings.json'
    panes = json.loads(pane_path.read_text(encoding='utf-8'))
    if not isinstance(panes, list):
        raise ValueError('Invalid saved panes')
    legacy = next((p for p in panes if p.get('id') == 'launcher' and p.get('role') == 'launcher'), None)
    if legacy is None:
        return
    if profile == 'generic':
        _write(pane_path, [p for p in panes if p is not legacy])
        return
    settings = json.loads(settings_path.read_text(encoding='utf-8')) if settings_path.exists() else {'version': 1, 'workspaces': []}
    if not isinstance(settings, dict) or settings.get('version', 1) != 1 or not isinstance(settings.get('workspaces', []), list):
        raise ValueError('Invalid saved workspace settings')
    ids = {p['id'] for p in panes}
    candidate, number = 'cmd', 2
    while candidate in ids:
        candidate, number = f'cmd-{number}', number + 1
    legacy['id'] = candidate
    legacy.setdefault('startSupportServices', True)
    executable = Path(legacy['command'][0]).stem.lower()
    if executable == 'cmd':
        legacy.update(role='shell', shellType='cmd', startupCommand='')
    else:
        legacy['role'] = 'custom'
    spaces = settings['workspaces']
    names = {space.get('name') for space in spaces}
    name, number = 'Consoles', 2
    while name in names:
        name, number = f'Consoles {number}', number + 1
    spaces.insert(0, {'id': str(uuid.uuid4()), 'name': name, 'layout': auto_tile([candidate]), 'maximized': None})
    _write(pane_path, panes)
    _write(settings_path, settings)
