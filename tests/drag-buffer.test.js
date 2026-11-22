import test from 'node:test';
import assert from 'node:assert/strict';
import { DragBuffer } from '../static/drag-buffer.js';

test('drag output is bounded by bytes and signals a replay on overflow', () => {
  const pending = new DragBuffer(8, 10);
  assert.equal(pending.push(new Uint8Array(4)), true);
  assert.equal(pending.push(new Uint8Array(4)), true);
  assert.equal(pending.bytes, 8);
  assert.equal(pending.push(new Uint8Array(1)), false);
  assert.equal(pending.bytes, 0);
  assert.equal(pending.frames.length, 0);
  assert.equal(pending.push(new Uint8Array(1)), false);
  assert.deepEqual(pending.take(), { frames: [], overflow: true });
  assert.equal(pending.push(new Uint8Array(1)), true);
});

test('many tiny frames cannot grow an unbounded frame array', () => {
  const pending = new DragBuffer(100, 2);
  assert.equal(pending.push(new Uint8Array(1)), true);
  assert.equal(pending.push(new Uint8Array(1)), true);
  assert.equal(pending.push(new Uint8Array(1)), false);
  assert.equal(pending.frames.length, 0);
  assert.equal(pending.take().overflow, true);
});

test('replay boundary keeps its order with buffered terminal data', () => {
  const pending = new DragBuffer(8, 4);
  const history = new Uint8Array([1]);
  const live = new Uint8Array([2]);
  assert.equal(pending.push(history), true);
  assert.equal(pending.markReplayEnd(7), true);
  assert.equal(pending.push(live), true);
  assert.deepEqual(pending.take(), { frames: [history, { replayEnd: 7 }, live], overflow: false });
});
