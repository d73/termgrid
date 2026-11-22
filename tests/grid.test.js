import test from 'node:test';
import assert from 'node:assert/strict';
import { clampRect, clampViewport, intersects, place, preset, snapEdge, swap } from '../static/grid.js';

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
test('presets do not overlap', () => {
  for (const kind of ['team', 'stack', 'focus']) {
    const values = Object.values(preset(['a', 'b', 'c', 'd'], kind));
    values.forEach((a, i) => values.slice(i + 1).forEach(b => assert.equal(intersects(a, b), false)));
  }
});
test('swap exchanges whole slots without mutating the input', () => {
  const layout = { a: { x: 0, y: 0, w: 3, h: 4 }, b: { x: 6, y: 5, w: 6, h: 7 } };
  const result = swap(layout, 'a', 'b');
  assert.deepEqual(result.a, layout.b); assert.deepEqual(result.b, layout.a);
  assert.equal(layout.a.x, 0);
});
test('edge docking fits all sides without overlap and rejects impossible capacity', () => {
  const layout = preset(['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h', 'i'], 'team');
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
