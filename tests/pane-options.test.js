import { test } from 'node:test';
import assert from 'node:assert/strict';
import { paneChoices } from '../static/pane-options.js';

const shells = [{ id: 'cmd', label: 'Command Prompt' }, { id: 'powershell', label: 'PowerShell' }];
test('AI choices order running shells before alphabetized agents and Other', () => {
  const panes = [{ status: 'running', shellType: 'cmd' }, { status: 'running', shellType: 'cmd' },
    { status: 'stopped', shellConfig: { shell: 'powershell' } }];
  assert.deepEqual(paneChoices({ panes, shells }).map(choice => choice.id), ['cmd', 'antigravity', 'claude', 'codex', 'other']);
  panes[2].status = 'running';
  assert.deepEqual(paneChoices({ panes, shells: [...shells].reverse() }).map(choice => choice.id), ['cmd', 'powershell', 'antigravity', 'claude', 'codex', 'other']);
  assert.equal(paneChoices({ panes, shells: [] }).length, 3);
  assert.deepEqual(paneChoices({ panes: [], shells }).map(choice => choice.id), ['antigravity', 'claude', 'codex', 'other']);
});
test('generic choices use available shells and no AI roles', () => {
  assert.deepEqual(paneChoices({ profile: 'generic', panes: [], shells: [...shells].reverse() }).map(choice => choice.id), ['cmd', 'powershell', 'other']);
  assert.deepEqual(paneChoices({ profile: 'generic', panes: [], shells: [] }), []);
});
