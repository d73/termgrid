import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { addRetiled, removeRetiled, autoRetile, clampRect, clampViewport, fitsDrop, intersects, place, snapEdge, swap } from '../static/grid.js';

test('membership changes retile in reading order and append the new pane', () => {
  const before = { a: {x: 0, y: 0, w: 6, h: 6}, b: {x: 6, y: 0, w: 6, h: 6}, c: {x: 0, y: 6, w: 12, h: 6} };
  const removed = removeRetiled(before, 'b');
  assert.deepEqual(removed, { a: {x: 0, y: 0, w: 6, h: 12}, c: {x: 6, y: 0, w: 6, h: 12} });
  const added = addRetiled(removed, 'd');
  assert.deepEqual(Object.keys(added), ['a', 'c', 'd']);
  assert.deepEqual(added.d, {x: 8, y: 0, w: 4, h: 12});
  assert.deepEqual(removeRetiled({ a: before.a }, 'a'), {});
});

test('auto-retile packs panes in reading order with full rows and viewport bounds', () => {
  for (let n = 1; n <= 20; n++) {
    const layout = Object.fromEntries(Array.from({ length: n }, (_, i) => [`p${i}`, { x: 0, y: n - i, w: 3, h: 3 }]));
    const result = autoRetile(layout), entries = Object.entries(result), rects = Object.values(result);
    assert.deepEqual(entries.map(([id]) => id), Object.keys(layout).reverse());
    rects.forEach((a, i) => {
      assert.ok(a.w >= 3 && a.h >= 3 && a.x + a.w <= 12);
      if (n <= 16) assert.ok(a.y + a.h <= 12);
      rects.slice(i + 1).forEach(b => assert.equal(intersects(a, b), false));
    });
    if (n <= 16) for (const y of new Set(rects.map(r => r.y))) assert.equal(rects.filter(r => r.y === y).reduce((s, r) => s + r.w, 0), 12);
  }
});

test('auto-retile uses the shared geometry in visual reading order', () => {
  const cases = JSON.parse(readFileSync(new URL('./fixtures/tiling-geometry.json', import.meta.url), 'utf8'));
  for (const [name, slots] of Object.entries(cases)) {
    const ids = slots.map((_, index) => `p${slots.length - index}`);
    // Start with the opposite insertion order and multiple panes on the same row.
    const input = Object.fromEntries(ids.map((id, index) => {
      const position = ids.length - index - 1;
      return [id, { x: (position % 4) * 3, y: Math.floor(position / 4) * 3, w: 3, h: 3 }];
    }));
    const result = autoRetile(input);
    assert.deepEqual(Object.keys(result), ids.reverse(), name);
    assert.deepEqual(Object.values(result).map(({ x, y, w, h }) => [x, y, w, h]), slots, name);
  }
});

test('clamps tile to the grid and minimum size', () => {
  assert.deepEqual(clampRect({ x: 20, y: -1, w: 20, h: 0 }), { x: 0, y: 0, w: 12, h: 3 });
});
test('placing a tile pushes collisions without overlaps', () => {
  const before = { a: { x: 0, y: 0, w: 6, h: 6 }, b: { x: 6, y: 0, w: 6, h: 6 } };
  const after = place(before, 'a', { x: 6, y: 0, w: 6, h: 6 });
  assert.equal(intersects(after.a, after.b), false);
  assert.equal(after.b.y, 6);
  assert.equal(before.b.y, 0);
});
test('swap exchanges whole slots without mutating the input', () => {
  const layout = { a: { x: 0, y: 0, w: 3, h: 4 }, b: { x: 6, y: 5, w: 6, h: 7 } };
  const result = swap(layout, 'a', 'b');
  assert.deepEqual(result.a, layout.b); assert.deepEqual(result.b, layout.a);
  assert.equal(layout.a.x, 0);
});
test('edge docking fits all sides without overlap and rejects impossible capacity', () => {
  const layout = autoRetile(Object.fromEntries('abcdefghi'.split('').map(id => [id, { x: 0, y: 0 }])));
  for (const edge of ['left', 'right', 'top', 'bottom']) {
    const result = snapEdge(layout, 'a', edge);
    const expected = { left: { x: 0, y: 0, w: 6, h: 12 }, right: { x: 6, y: 0, w: 6, h: 12 },
      top: { x: 0, y: 0, w: 12, h: 6 }, bottom: { x: 0, y: 6, w: 12, h: 6 } };
    assert.deepEqual(result.a, expected[edge]);
    const values = Object.values(result);
    assert.equal(values.length, 9);
    values.forEach((a, i) => {
      assert.ok(a.x >= 0 && a.y >= 0 && a.x + a.w <= 12 && a.y + a.h <= 12 && a.w >= 3 && a.h >= 3);
      values.slice(i + 1).forEach(b => assert.equal(intersects(a, b), false));
    });
  }
  assert.equal(snapEdge({ ...layout, j: { x: 0, y: 0, w: 3, h: 3 } }, 'a', 'left'), null);
});
test('viewport clamp respects both axes', () => {
  assert.deepEqual(clampViewport({ x: 20, y: 30, w: 6, h: 6 }), { x: 6, y: 6, w: 6, h: 6 });
});
test('a saved scrollable layout can swap slots and dock', () => {
  const layout = {
    a: { x: 0, y: 0, w: 12, h: 8 }, b: { x: 0, y: 8, w: 12, h: 8 },
    c: { x: 0, y: 16, w: 12, h: 8 }, d: { x: 0, y: 24, w: 12, h: 8 },
  };
  const swapped = swap(layout, 'a', 'b');
  assert.deepEqual(swapped.a, layout.b);
  assert.deepEqual(swapped.b, layout.a);
  for (const edge of ['left', 'right', 'top', 'bottom']) {
    assert.ok(fitsDrop(layout, snapEdge(layout, 'a', edge)));
  }
});
test('open moves may leave old overflow untouched but may not create new overflow', () => {
  const before = { a: { x: 0, y: 0, w: 3, h: 3 }, b: { x: 0, y: 16, w: 3, h: 3 } };
  assert.equal(fitsDrop(before, { ...before, a: { ...before.a, x: 3 } }), true);
  assert.equal(fitsDrop(before, { ...before, b: { ...before.b, y: 17 } }), false);
});
