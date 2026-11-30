"""Write isolated JSONC layouts for service and ConPTY tests."""

import json
import shutil
import sys
import tempfile
import time

if __package__:
    from ._test_paths import ROOT
else:
    from _test_paths import ROOT


class RetryTemporaryDirectory(tempfile.TemporaryDirectory):
    def cleanup(self):
        # A detached service can hold its log briefly after releasing the profile lock.
        for attempt in range(20):
            try:
                return super().cleanup()
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(0.1)


def isolated_app(directory, *, source=ROOT):
    """Create an app root so subprocess profile data stays inside its fixture."""
    app = directory / 'app'
    shutil.copytree(source / 'backend', app / 'backend', ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copytree(source / 'config', app / 'config')
    shutil.copytree(source / 'static', app / 'static')
    return app


def write_layout(directory, workspaces, *, recipes=None, settings=None, keep_running=False,
                 profile='generic', port=8792):
    catalog = directory / 'templates.jsonc'
    if recipes is None:
        recipes = {'terminal': {'executable': sys.executable, 'args': ['${name}'],
                                'cwd': str(directory), 'autoStart': False}}
    catalog.write_text(json.dumps({'pane_templates': recipes}), encoding='utf-8')
    layout = directory / 'test.jsonc'
    raw = {'profile': profile, 'port': port, 'template_file': catalog.name, 'workspaces': workspaces,
           'keep_running_without_browser': keep_running}
    if settings is not None:
        raw['settings'] = settings
    layout.write_text('// Keep this layout note.\n' + json.dumps(raw, indent=2), encoding='utf-8')
    return layout


def write_pane_layout(directory, panes=(), *, port=8792, profile='generic'):
    recipes, entries = {}, []
    for definition in panes:
        pane_id = definition['id']
        executable, *args = definition['command']
        recipe = {key: value for key, value in definition.items() if key not in {'id', 'title', 'command'}}
        recipes[pane_id] = {'executable': executable, 'args': args, 'autoStart': False} | recipe
        entries.append({'id': pane_id, 'name': definition['title'], 'template': pane_id})
    return write_layout(directory, [{'workspace': 'Workspace', 'panes': entries}], recipes=recipes,
                        profile=profile, port=port)
