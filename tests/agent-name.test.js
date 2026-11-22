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

test('long stems fit the limit while avoiding collisions as suffixes grow', () => {
  const stem = 'team-' + 'a'.repeat(35);
  const panes = [{ role: 'claude', agentName: stem }];
  for (let n = 2; n < 10; n++) panes.push({ id: `agent-${stem.slice(0, 39)}${n}` });
  const suggestion = suggestAgentName(panes, 'claude', 'Team');
  assert.equal(suggestion, `${stem.slice(0, 38)}10`);
  assert.equal(suggestion.length, 40);
  assert.match(suggestion, /^[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?$/);
});

test('a numbered identity at the length limit produces a valid new suggestion', () => {
  const existing = 'b'.repeat(39) + '1';
  assert.equal(suggestAgentName([{ role: 'codex', agentName: existing }], 'codex', 'Team'), 'b'.repeat(39) + '2');
});
