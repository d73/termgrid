import test from 'node:test';
import assert from 'node:assert/strict';
import { bindPanelActions, showModal, closeModal } from '../static/dialogs/modal.js';

test('reset the shared form before a close handler opens the next modal', () => {
  const nodes = new Map();
  function element() {
    const classes = new Set(['settings-dialog', 'restart-confirm', 'add-pane-dialog']);
    return {
      hidden: true, disabled: true, noValidate: true, classes,
      classList: { remove: (...names) => names.forEach(name => classes.delete(name)) },
      removeAttribute(name) { delete this[name]; },
    };
  }
  const dialog = Object.assign(new EventTarget(), element(), {
    dataset: {},
    querySelector(selector) {
      if (!nodes.has(selector)) nodes.set(selector, element());
      return nodes.get(selector);
    },
    showModal() { this.open = true; },
    close(value) {
      this.returnValue = value;
      this.open = false;
      this.dispatchEvent(new Event('close'));
    },
  });
  const confirm = dialog.querySelector('.dialog-actions [value="confirm"]');
  confirm.classes.add('destructive-action');
  confirm.title = 'Restart pane';
  let focused = false;
  showModal(dialog, result => {
    assert.equal(result, 'confirm');
    assert.equal(dialog.classes.size, 0);
    assert.equal(dialog.querySelector('form').noValidate, false);
    assert.equal(dialog.querySelector('.dialog-body').hidden, false);
    assert.equal(confirm.textContent, 'Confirm');
    assert.equal(confirm.hidden || confirm.disabled, false);
    assert.equal(confirm.title, undefined);
    assert.ok(!confirm.classes.has('destructive-action'));
    showModal(dialog, () => {}, { focus() { focused = true; } });
  });
  closeModal(dialog, 'confirm');
  assert.ok(focused && dialog.open);
  assert.equal(dialog.returnValue, '');
});

test('pending panel actions block cancellation and repeated clicks, then recover on failure', async () => {
  const alert = {};
  const panel = { querySelector: () => alert };
  const click = { stopPropagation() {}, target: { closest: () => ({}) } };
  let calls = 0;
  let reject;
  bindPanelActions(panel, (_, run) => run(() => {
    calls++;
    return new Promise((_, fail) => { reject = fail; });
  }));
  const pending = panel.onclick(click);
  panel.onclick(click);
  assert.equal(calls, 1);
  assert.equal(panel.inert, true);
  const cancel = new Event('cancel', {cancelable: true});
  panel.oncancel(cancel);
  assert.equal(cancel.defaultPrevented, true);
  reject(new Error('Save failed'));
  await pending;
  assert.equal(alert.textContent, 'Save failed');
  assert.equal(panel.inert, false);
  const retry = new Event('cancel', {cancelable: true});
  panel.oncancel(retry);
  assert.equal(retry.defaultPrevented, false);
});
