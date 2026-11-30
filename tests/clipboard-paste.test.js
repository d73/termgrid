import test from 'node:test';
import assert from 'node:assert/strict';
import { pasteFromClipboard } from '../static/clipboard-paste.js';

function setup(t, { clipboard, permission, focused = true } = {}) {
  const events = [];
  t.mock.getter(globalThis, 'navigator', () => ({ clipboard, permissions: permission && { query: permission } }));
  globalThis.document = { hasFocus: () => focused };
  t.after(() => { delete globalThis.document; });
  return {
    events,
    paste: () => pasteFromClipboard(
      { focus: () => events.push('focus') },
      text => events.push(['paste', text]),
      notice => events.push(['notice', notice]),
    ),
  };
}

test('focuses the clicked terminal before reading and preserves the paste callback', async t => {
  const clipboard = { async readText() {
    assert.equal(this, clipboard);
    assert.deepEqual(events, ['focus']);
    return 'line one\nline two';
  } };
  const { events, paste } = setup(t, { clipboard });
  await paste();
  assert.deepEqual(events, ['focus', ['paste', 'line one\nline two']]);
});

const permissionDenied = new DOMException('Read permission denied.', 'NotAllowedError');
const rejectsPermission = { readText: () => Promise.reject(permissionDenied) };
const rejectionCases = [
  ['unavailable clipboard read', { clipboard: {} }, /unavailable.*Ctrl\+V.*E_CLIPBOARD_UNAVAILABLE/],
  ['blocked clipboard permission', { clipboard: rejectsPermission, permission: async () => ({ state: 'denied' }) }, /site settings.*Ctrl\+V.*E_CLIPBOARD_DENIED/],
  ['pending clipboard permission', { clipboard: rejectsPermission, permission: async ({ name }) => {
    assert.equal(name, 'clipboard-read');
    return { state: 'prompt' };
  } }, /browser prompt.*Ctrl\+V.*E_CLIPBOARD_PROMPT/],
  ['unfocused document', { clipboard: rejectsPermission, focused: false }, /Focus the TermGrid window.*Ctrl\+V.*E_CLIPBOARD_UNFOCUSED/],
  ['unsupported permission query', { clipboard: rejectsPermission, permission: async () => { throw new TypeError(); } }, /Ctrl\+V.*\(E_CLIPBOARD\)$/],
  ['unknown read failure', { clipboard: { readText: () => { throw new Error('Read failed'); } } }, /Try again.*Ctrl\+V.*\(E_CLIPBOARD\)$/],
];

for (const [name, options, message] of rejectionCases) {
  test(`${name} leaves the terminal focused and explains the recovery`, async t => {
    const { events, paste } = setup(t, options);
    await paste();
    assert.equal(events.length, 2);
    assert.equal(events[0], 'focus');
    assert.equal(events[1][0], 'notice');
    assert.match(events[1][1], message);
  });
}
