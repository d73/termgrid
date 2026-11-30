import { test } from 'node:test';
import assert from 'node:assert/strict';
import { paneBadge, paneChoiceIndex, paneChoices, suggestPaneName } from '../static/pane-options.js';

test('pane selection starts empty unless a matching recipe is requested', () => {
  const choices = [{ id: 'worker-a' }, { id: 'worker-b' }];
  assert.equal(paneChoiceIndex(choices, null), -1);
  assert.equal(paneChoiceIndex(choices, 'unknown'), -1);
  assert.equal(paneChoiceIndex(choices, 'worker-b'), 1);
});

test('pane badges use supplied artwork and fall back for unknown services', () => {
  assert.deepEqual(paneBadge({ icon: 'unknown', kind: 'pane' }), { icon: 'custom' });
  assert.deepEqual(paneBadge({ kind: 'shell' }), { icon: 'terminal', background: '#334155' });
  assert.deepEqual(paneBadge({ badge: { colors: ['#4285f4', '#00bfa5'], fillPath: 'M0 0Z' } }), {
    background: 'linear-gradient(135deg, #4285f4, #00bfa5)', fillPath: 'M0 0Z', strokePath: undefined,
  });
});

test('pane badges retain their background and fallback with a static SVG', () => {
  assert.deepEqual(paneBadge({
    kind: 'shell', badge: { colors: ['#334155', '#234567'], iconFile: 'assets/badges/shell_2.svg' },
  }), {
    icon: 'terminal', background: 'linear-gradient(135deg, #334155, #234567)', iconFile: 'assets/badges/shell_2.svg',
  });
  for (const iconFile of [
    'https://example.com/assets/badges/icon.svg', '/assets/badges/icon.svg',
    'assets/badges/../icon.svg', 'assets/badges/%2e%2e.svg', 'assets/badges/icon.svg?query',
  ]) {
    assert.deepEqual(paneBadge({ badge: { colors: ['#334155'], iconFile } }), { icon: 'custom' });
  }
});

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
