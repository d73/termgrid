import { test } from 'node:test';
import assert from 'node:assert/strict';
import { paneChoices, suggestPaneName } from '../static/pane-options.js';

test('pane choices preserve the active catalog metadata and order', () => {
  const catalog = [
    { id: 'manual-tool', label: 'Manual tool', kind: 'pane', autoStart: false },
    { id: 'alternate-shell', label: 'Shell', kind: 'shell', configurable: true },
  ];
  assert.deepEqual(paneChoices({ catalog }), catalog);
  assert.deepEqual(paneChoices({}), []);
});

test('suggested pane names use only the catalog label and existing titles', () => {
  assert.equal(suggestPaneName([{ title: 'big bird' }, { title: 'Big Bird 2' }], 'Big Bird'), 'Big Bird 3');
  const longLabel = 'A'.repeat(80);
  assert.equal(suggestPaneName([{ title: longLabel }], longLabel), `${'A'.repeat(78)} 2`);
});
