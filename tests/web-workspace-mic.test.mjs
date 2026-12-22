import test from 'node:test';
import assert from 'node:assert/strict';
import { createWebWorkspaces } from '../static/web-workspaces.js';

test('only local aiChat receives origin-scoped microphone delegation before navigation', t => {
  let frame;
  const link = { setAttribute() {} };
  const view = { querySelector: tag => tag === 'iframe' ? frame : link, setAttribute() {} };
  const template = { content: { firstElementChild: { cloneNode: () => view } } };
  globalThis.document = { querySelector: () => template };
  globalThis.location = new URL('http://127.0.0.1:9001/');
  t.after(() => {
    delete globalThis.document;
    delete globalThis.location;
  });
  for (const [origin, allowed] of [
    ['http://localhost:8338', true],
    ['http://127.0.0.1:8338', true],
    ['http://127.0.0.1:8339', false],
    ['https://localhost.example.org:8338', false],
  ]) {
    let policy;
    frame = { dataset: {}, set src(value) { policy = this.allow ?? ''; } };
    const space = { id: 'chat', type: 'web', name: 'aiChat', url: origin };
    createWebWorkspaces({ after() {} }, () => {})(space, [space]);
    assert.equal(policy, allowed ? 'microphone ' + origin : '');
  }
});
