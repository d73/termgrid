import test from 'node:test';
import assert from 'node:assert/strict';
import { preferences, validatePreferences } from '../static/settings-preferences.js';

test('exports preferences without workspace or unknown data', () => {
  assert.deepEqual(preferences({ theme: 'dark', workspaces: [{ id: 'private' }], preset: 'stack', fontSize: 14 }), { theme: 'dark', fontSize: 14 });
});
test('round trips Queue and Steer and rejects invalid turn actions atomically', () => {
  for (const action of ['queue', 'steer']) {
    const values = preferences({ managedTurnAction: action, workspace: 'private' });
    assert.deepEqual(validatePreferences({ version: 1, preferences: values }), { managedTurnAction: action });
  }
  const current = { managedTurnAction: 'steer', fontSize: 14 };
  for (const invalid of ['Queue', 'send', null, true]) {
    assert.throws(() => Object.assign(current, validatePreferences({
      version: 1, preferences: { fontSize: 20, managedTurnAction: invalid },
    })));
    assert.deepEqual(current, { managedTurnAction: 'steer', fontSize: 14 });
  }
});

test('accepts valid values and rejects unknown or malformed settings', () => {
  assert.deepEqual(validatePreferences({ version: 1, preferences: { theme: 'light', fontSize: 15, multilinePasteGuard: true } }), { theme: 'light', fontSize: 15, multilinePasteGuard: true });
  for (const key of ['saveLayoutOnEdit', 'preset']) {
    assert.throws(() => validatePreferences({ version: 1, preferences: {theme: 'dark', [key]: true} }));
  }
  for (const value of [null, {}, { version: 1, preferences: {} }, { version: 1, preferences: { fontSize: 999 } }, { version: 1, preferences: { workspaces: [] } }, { version: 1, preferences: { cursorBlink: 'false' } }]) {
    assert.throws(() => validatePreferences(value));
  }
});
