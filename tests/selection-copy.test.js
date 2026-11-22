import test from 'node:test';
import assert from 'node:assert/strict';
import { installSelectionCopy } from '../static/selection-copy.js';

test('selection copy respects the setting and preserves Ctrl+C interrupt without selection', async () => {
  const handlers = {}, documentHandlers = {}, copied = [], notices = [];
  Object.defineProperty(globalThis, 'navigator', { configurable: true, value: { clipboard: { writeText: async text => copied.push(text) } } });
  globalThis.document = { addEventListener: (name, fn) => documentHandlers[name] = fn, removeEventListener: name => delete documentHandlers[name] };
  let selected = 'highlighted', enabled = false, keyHandler;
  const term = { getSelection: () => selected, hasSelection: () => !!selected, attachCustomKeyEventHandler: fn => keyHandler = fn };
  const element = { addEventListener: (name, fn) => handlers[name] = fn };
  installSelectionCopy(term, element, () => enabled, text => notices.push(text));
  const event = (button = 0) => ({ button, preventDefault() { this.prevented = true; }, stopImmediatePropagation() { this.stopped = true; } });
  handlers.mousedown(event()); documentHandlers.mouseup(event());
  await new Promise(resolve => setTimeout(resolve, 5));
  assert.deepEqual(copied, []);
  const ctrlC = { type:'keydown', key:'c', ctrlKey:true, preventDefault() { this.prevented = true; } };
  assert.equal(keyHandler(ctrlC), false); assert.equal(ctrlC.prevented, true); assert.deepEqual(copied, ['highlighted']);
  const right = event(2); handlers.mousedown(right); assert.equal(right.stopped, true);
  const menu = event(2); handlers.contextmenu(menu); assert.equal(menu.prevented, true); assert.deepEqual(copied, ['highlighted', 'highlighted']);
  enabled = true; handlers.mousedown(event()); documentHandlers.mouseup(event());
  await new Promise(resolve => setTimeout(resolve, 5));
  assert.deepEqual(copied, ['highlighted', 'highlighted', 'highlighted']);
  selected = ''; assert.equal(keyHandler({ ...ctrlC, prevented:false }), true);
  const emptyRight = event(2); handlers.mousedown(emptyRight); handlers.contextmenu(emptyRight); assert.equal(emptyRight.prevented, undefined);
  assert.deepEqual(notices, []);
});
