import test from 'node:test';
import assert from 'node:assert/strict';
import { refreshSiblingNames, mergeDesktopSettings, writeHostedLayout } from '../static/desktop.js';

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

test('native close targets only the current workspace and preserves the bootstrap roster', async t => {
  const { desktopWorkspace } = await import('../static/desktop.js');
  const sent = [];
  const bridge = { postMessage: message => sent.push(message), addEventListener() {} };
  globalThis.window = { chrome: { webview: bridge }, addEventListener() {} };
  globalThis.location = { hash: '#desktop=two' };
  globalThis.document = { body: { classList: { add() {} } }, querySelector: () => ({ remove() {} }) };
  t.after(() => {
    delete globalThis.window;
    delete globalThis.location;
    delete globalThis.document;
  });
  const host = desktopWorkspace({ closest: () => ({}) }, { settings: structuredClone(base) });
  host.closeWorkspace();
  assert.deepEqual(sent, [{ action: 'closeEmpty', target: 'two' }]);
  assert.deepEqual(host.roster().order, ['one', 'two']);
});

test('sibling rename updates tab and baseline without replacing local edits', () => {
  const saved = structuredClone(base), view = structuredClone(base), latest = structuredClone(base);
  view.workspaces[0].name = 'Editing';
  latest.workspaces.reverse();
  latest.workspaces[0].name = 'Planning';
  latest.workspaces[0].layout = { other: {} };
  assert.equal(refreshSiblingNames(view, saved, latest, 'one'), true);
  assert.equal(view.workspaces[0].name, 'Editing');
  assert.equal(view.workspaces[1].name, 'Planning');
  assert.equal(saved.workspaces[1].name, 'Planning');
  assert.deepEqual(view.workspaces[1].layout, {});
  assert.equal(refreshSiblingNames(view, saved, latest, 'one'), false);
});
