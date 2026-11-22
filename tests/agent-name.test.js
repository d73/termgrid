import test from 'node:test';
import assert from 'node:assert/strict';
import { suggestAgentName } from '../static/agent-name.js';

test('suggests the next available identity from the selected role', () => {
  const panes = [
    { role: 'codex', agentName: 't-c1' }, { role: 'codex', agentName: 't-c2' },
    { role: 'claude', agentName: 't-claude' }, { role: 'antigravity', agentName: 't-agy' },
  ];
  assert.equal(suggestAgentName(panes, 'codex', 'Other'), 't-c3');
  assert.equal(suggestAgentName(panes, 'claude', 'Other'), 't-claude2');
  assert.equal(suggestAgentName(panes, 'antigravity', 'Other'), 't-agy2');
});

test('uses other existing prefixes and avoids names reserved by other roles or pane IDs', () => {
  const panes = [
    { role: 'codex', agentName: 'blue-worker1' }, { role: 'codex', agentName: 'blue-worker2' },
    { role: 'claude', agentName: 'blue-worker3' }, { id: 'agent-blue-worker4' },
  ];
  assert.equal(suggestAgentName(panes, 'codex', 'Other'), 'blue-worker5');
  assert.equal(suggestAgentName([], 'codex', 'Team B'), 'team-b-codex');
});
