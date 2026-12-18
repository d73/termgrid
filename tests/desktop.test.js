import test from 'node:test';
import assert from 'node:assert/strict';
import { mergeDesktopSettings } from '../static/desktop.js';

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
