import test from 'node:test';
import assert from 'node:assert/strict';
import { hostWorkspaces, mergeDesktopSettings, writeHostedLayout } from '../static/desktop.js';

const base = {
  activeWorkspaceId: 'one', theme: 'system',
  workspaces: [{ id: 'one', layout: {} }, { id: 'two', layout: {} }],
};

test('desktop merges independent workspace writes and keeps remote preferences', () => {
  const left = structuredClone(base), right = structuredClone(base);
  left.workspaces[0].layoutStyle = 'columns';
  left.theme = 'dark';
  right.workspaces[1].layoutStyle = 'rows';
  right.activeWorkspaceId = 'two';
  mergeDesktopSettings(base, right, left, 'two');
  assert.deepEqual(right.workspaces.map(space => space.layoutStyle), ['columns', 'rows']);
  assert.equal(right.theme, 'dark');
  assert.equal(right.activeWorkspaceId, 'one');
});

test('desktop rejects overlapping changes, roster replacement and missing views', () => {
  for (const edit of [
    settings => { settings.workspaces[0].name = 'renamed'; },
    settings => settings.workspaces.reverse(),
    settings => settings.workspaces.pop(),
    settings => { settings.theme = 'light'; },
  ]) {
    const current = structuredClone(base);
    edit(current);
    assert.throws(() => mergeDesktopSettings(base, { ...base, theme: 'dark' }, current, 'one'),
      { code: 'layout_conflict' });
  }
  assert.throws(() => mergeDesktopSettings(base, null, base, 'missing'), { code: 'layout_conflict' });
});

test('mixed host rosters preserve order, legacy defaults and terminal ownership', () => {
  const spaces = [
    { id: 'native', host: 'webview2' }, { id: 'old', type: 'web' },
    { id: 'chrome', host: 'chrome', type: 'web' }, { id: 'grid' },
    { id: 'page', host: 'webview2', type: 'web' },
  ];
  assert.deepEqual(hostWorkspaces(spaces, true).map(s => s.id), ['native', 'page']);
  assert.deepEqual(hostWorkspaces(spaces, false).map(s => s.id), ['old', 'chrome', 'grid']);
  assert.deepEqual(hostWorkspaces([spaces[2]], true), []);
  assert.deepEqual(hostWorkspaces(base.workspaces, true), base.workspaces);
  assert.deepEqual(hostWorkspaces(base.workspaces, false), base.workspaces);
});

test('saving a second layout edit tolerates reordered host metadata from the server', () => {
  const saved = { workspaces: [{ id: 'one', host: 'webview2', layoutStyle: 'columns' }] };
  const server = { workspaces: [{ id: 'one', layoutStyle: 'columns', host: 'webview2' }] };
  const next = structuredClone(saved);
  next.workspaces[0].layoutStyle = 'rows';
  mergeDesktopSettings(saved, next, server, 'one');
  assert.equal(next.workspaces[0].layoutStyle, 'rows');
  server.workspaces[0].host = 'chrome';
  assert.throws(() => mergeDesktopSettings(saved, next, server, 'one'), { code: 'layout_conflict' });
});

test('a cross-host revision race retries only a settings write and keeps the other host edit', async () => {
  let revision = 0;
  const current = structuredClone(base);
  const transport = { bootstrap: async () => ({ settings: structuredClone(current), revision }) };
  const proposed = structuredClone(base);
  proposed.workspaces[0].layoutStyle = 'columns';
  const conflict = Object.assign(new Error('stale'), { code: 'layout_conflict' });
  const saved = await writeHostedLayout(transport, (version, settings) => {
    if (!version) {
      current.workspaces[1].layoutStyle = 'rows';
      revision++;
      throw conflict;
    }
    return settings;
  }, base, proposed, 'one');
  assert.deepEqual(saved.workspaces.map(s => s.layoutStyle), ['columns', 'rows']);
  let calls = 0;
  await assert.rejects(writeHostedLayout(transport, () => {
    calls++;
    throw conflict;
  }, base, null, 'one'), { code: 'layout_conflict' });
  assert.equal(calls, 1);
});
