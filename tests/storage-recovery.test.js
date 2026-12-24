import test from 'node:test';
import assert from 'node:assert/strict';
import { restorePreferences } from '../static/settings-preferences.js';
import { brakeMode, composerPair } from '../static/hotkeys.js';
import { desktopWorkspace } from '../static/desktop.js';

function globals(t, values) {
  for (const [key, value] of Object.entries(values)) {
    const previous = Object.getOwnPropertyDescriptor(globalThis, key);
    Object.defineProperty(globalThis, key, {value, configurable: true});
    t.after(() => {
      if (previous) Object.defineProperty(globalThis, key, previous);
      else delete globalThis[key];
    });
  }
}

function blocked() { throw new Error('storage unavailable'); }

test('blocked storage keeps emergency stop and composer defaults usable', t => {
  globals(t, {localStorage: {getItem: blocked, setItem: blocked}});
  restorePreferences({showEmergencyStop: false, suitePreferences: {composer: 'Ctrl+Enter|Enter'}});
  assert.equal(brakeMode(), 'enabled');
  assert.deepEqual(composerPair(), ['Enter', 'Shift+Enter']);
});

test('a failed write does not announce a change or block other preferences', t => {
  const events = [], data = new Map();
  const storage = {
    getItem: key => data.get(key) ?? null,
    setItem(key, value) {
      if (key === 'showEmergencyStop') throw new Error('quota exceeded');
      data.set(key, value);
    },
  };
  globals(t, {localStorage: storage, window: {dispatchEvent: e => events.push(e.type)}});
  restorePreferences({showEmergencyStop: false, suitePreferences: {composer: 'Ctrl+Enter|Enter'}});
  assert.deepEqual(events, ['suite-change']);
  assert.equal(brakeMode(), 'enabled');
  assert.deepEqual(composerPair(), ['Ctrl+Enter', 'Enter']);
  storage.setItem = (key, value) => data.set(key, value);
  restorePreferences({showEmergencyStop: false});
  assert.equal(brakeMode(), 'hidden');
  restorePreferences({suitePreferences: {hotkeys: '{"stop":[]}'}});
  assert.equal(brakeMode(), 'disabled');
});

for (const mode of ['blocked', 'quota', 'expired', 'normal']) {
  test('native settings handoff with ' + mode + ' storage', t => {
    let receive, fits = 0;
    const opened = [], notices = [], sent = [], data = new Map();
    const bridge = {
      addEventListener(type, callback) { receive = callback; },
      postMessage(message) { sent.push(message); },
    };
    const storage = {
      getItem: mode === 'blocked' ? blocked : key => data.get(key),
      removeItem: mode === 'blocked' ? blocked : key => data.delete(key),
      setItem: mode === 'quota' ? blocked : (key, value) => data.set(key, value),
    };
    globals(t, {
      localStorage: storage, location: {hash: '#desktop=a'},
      window: {chrome: {webview: bridge}, addEventListener() {}, dispatchEvent() {}},
      document: {
        body: {classList: {add() {}}},
        querySelector: () => ({remove() {}}),
        createElement: () => ({dataset: {}, setAttribute() {}}),
      },
      requestAnimationFrame: callback => callback(),
    });
    const tabs = {closest() {}, replaceChildren() {}, append() {}};
    const state = {settings: {workspaces: [{id: 'a'}, {id: 'b'}]}};
    const host = desktopWorkspace(tabs, state, msg => notices.push(msg), () => fits++);
    host.onSettings(section => opened.push(section));
    data.set('suite.open.a', String(mode === 'expired' ? 1 : Date.now() + 15000));
    data.set('suite.open.a.section', 'fonts');
    receive({data: {detached: []}});
    receive({data: {detached: []}});
    assert.equal(fits, 2);
    assert.deepEqual(opened, ['normal', 'quota'].includes(mode) ? ['fonts'] : []);
    if (mode !== 'blocked') assert.equal(data.has('suite.open.a.section'), false);
    host.selectSettings('b', 'themes');
    const failed = ['blocked', 'quota'].includes(mode);
    assert.equal(notices.length, failed ? 1 : 0);
    assert.deepEqual(sent, failed ? [] : [{action: 'select', target: 'b'}]);
  });
}
