import test from 'node:test';
import assert from 'node:assert/strict';
import { startBrowserDiagnostics } from '../static/browser-diagnostics.js';

test('diagnostics defer sends, correlate events and drop failures without retry', async t => {
  const reports = [];
  const scheduled = [];
  t.mock.method(globalThis, 'setTimeout', callback => scheduled.push(callback));
  const report = startBrowserDiagnostics(async entry => {
    reports.push(entry);
    if (entry.event === 'renderer_selected') throw new Error('offline');
  }, () => 4);
  report('renderer_selected', { renderer: 'webgl' });
  report('renderer_selected', { renderer: 'webgl' });
  report('webgl_context_lost');
  report('renderer_fallback', { renderer: 'dom' });

  assert.equal(reports.length, 0);
  assert.equal(scheduled.length, 1);
  await scheduled.shift()();
  assert.deepEqual(reports.map(({ event }) => event),
    ['renderer_startup', 'renderer_selected', 'webgl_context_lost', 'renderer_fallback']);
  const { pageId } = reports[0];
  assert.match(pageId, /^[0-9a-f]{16}$/);
  for (const entry of reports) {
    assert.equal(entry.pageId, pageId);
    assert.equal(entry.paneCount, 4);
    assert.equal(entry.timestamp, new Date(entry.timestamp).toISOString());
  }
  report('renderer_selected', { renderer: 'dom' });
  assert.equal(scheduled.length, 0);
});

test('visible long tasks report the longest entry once per interval', async t => {
  let now = 100;
  let observe;
  let observeOptions;
  const page = new EventTarget();
  page.visibilityState = 'visible';
  const scheduled = [];
  const reports = [];
  globalThis.document = page;
  globalThis.PerformanceObserver = class {
    static supportedEntryTypes = ['longtask'];
    constructor(callback) { observe = entries => callback({ getEntries: () => entries }); }
    observe(options) { observeOptions = options; }
  };
  t.after(() => {
    delete globalThis.document;
    delete globalThis.PerformanceObserver;
  });
  t.mock.method(performance, 'now', () => now);
  t.mock.method(globalThis, 'setTimeout', callback => scheduled.push(callback));
  startBrowserDiagnostics(async entry => reports.push(entry), () => 2);
  assert.deepEqual(observeOptions, { type: 'longtask' });

  now = 300;
  observe([{ startTime: 90, duration: 210 }, { startTime: 105, duration: 80.6 },
    { startTime: 200, duration: 55 }]);
  observe([{ startTime: 240, duration: 60 }]);
  await scheduled.shift()();
  assert.deepEqual(reports.map(({ event }) => event), ['renderer_startup', 'long_task']);
  assert.equal(reports[1].durationMs, 81);
  assert.equal(reports[1].timestamp, new Date(performance.timeOrigin + 105).toISOString());

  now = 30_500;
  page.visibilityState = 'hidden';
  page.dispatchEvent(new Event('visibilitychange'));
  observe([{ startTime: 30_350, duration: 100 }]);
  page.visibilityState = 'visible';
  page.dispatchEvent(new Event('visibilitychange'));
  observe([{ startTime: 30_350, duration: 100 }]);
  assert.equal(scheduled.length, 0);

  now = 30_650;
  observe([{ startTime: 30_550, duration: 100 }]);
  await scheduled.shift()();
  assert.equal(reports[2].durationMs, 100);
});
