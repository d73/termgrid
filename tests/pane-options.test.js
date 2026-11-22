import { test } from 'node:test';
import assert from 'node:assert/strict';
import { paneChoices } from '../static/pane-options.js';

const shells = [{ id: 'cmd', label: 'Command Prompt' }, { id: 'powershell', label: 'PowerShell' }];
test('AI choices include only installed shell types with running panes', () => {
  const panes = [{ status: 'running', shellType: 'cmd' }, { status: 'running', shellType: 'cmd' },
    { status: 'stopped', shellConfig: { shell: 'powershell' } }];
  assert.deepEqual(paneChoices({ panes, shells }).map(choice => choice.id), ['claude', 'antigravity', 'codex', 'cmd', 'other']);
  panes[2].status = 'running';
  assert.deepEqual(paneChoices({ panes, shells }).map(choice => choice.id), ['claude', 'antigravity', 'codex', 'cmd', 'other', 'powershell']);
  assert.equal(paneChoices({ panes, shells: [] }).length, 3);
  assert.deepEqual(paneChoices({ panes: [], shells }).map(choice => choice.id), ['claude', 'antigravity', 'codex', 'other']);
});
test('generic choices use available shells and no AI roles', () => {
  assert.deepEqual(paneChoices({ profile: 'generic', panes: [], shells }).map(choice => choice.id), ['cmd', 'other', 'powershell']);
  assert.deepEqual(paneChoices({ profile: 'generic', panes: [], shells: [] }), []);
});
