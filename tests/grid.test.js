import test from 'node:test';
import assert from 'node:assert/strict';
import { clampRect, intersects, place, preset } from '../static/grid.js';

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
