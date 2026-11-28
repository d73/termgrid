import test from 'node:test';
import assert from 'node:assert/strict';
import { ServerTransport } from '../static/transport.js';

test('session token is sent in headers and only the one-time ticket appears in the socket URL', async () => {
  const requests = [];
  const sockets = [];
  const originalFetch = globalThis.fetch;
  const originalLocation = globalThis.location;
  const originalSocket = globalThis.WebSocket;
  globalThis.location = { protocol: 'http:', host: '127.0.0.1:8791' };
  globalThis.fetch = async (path, options) => {
    requests.push({ path, options });
    const value = path === '/api/bootstrap' ? { sessionToken: 'secret-session', settings: {}, panes: [] }
      : path === '/api/ws-ticket' ? { ticket: 'single-use' } : { settings: {} };
    return { ok: true, json: async () => value };
  };
  globalThis.WebSocket = class {
    static OPEN = 1;
    constructor(url) { this.url = url; this.readyState = 1; this.listeners = {}; sockets.push(this); }
    addEventListener(name, callback) { this.listeners[name] = callback; }
    send() {}
    close() {}
  };
  try {
    const transport = new ServerTransport(() => {});
    const bootstrap = await transport.bootstrap();
    assert.equal(bootstrap.sessionToken, undefined);
    await transport.saveSettings({ version: 1 });
    const ownership = [];
    const connection = transport.connect('pane-1', () => {}, () => {}, () => {}, value => ownership.push(value));
    await new Promise(resolve => setTimeout(resolve, 0));
    assert.equal(requests[1].options.headers.get('X-Termgrid-Token'), 'secret-session');
    assert.equal(requests[2].options.headers.get('X-Termgrid-Token'), 'secret-session');
    assert.match(sockets[0].url, /ticket=single-use/);
    assert.equal(sockets[0].url.includes('secret-session'), false);
    sockets[0].listeners.message({ data: JSON.stringify({ inputOwner: true }) });
    sockets[0].listeners.message({ data: JSON.stringify({ inputOwner: false }) });
    assert.deepEqual(ownership, [true, false]);
    const presence = transport.connectPresence();
    await new Promise(resolve => setTimeout(resolve, 0));
    assert.equal(JSON.parse(requests[3].options.body).purpose, 'presence');
    assert.equal(requests[3].options.headers.get('X-Termgrid-Token'), 'secret-session');
    assert.match(sockets[1].url, /\/ws\/presence\?ticket=single-use/);
    assert.equal(sockets[1].url.includes('secret-session'), false);
    presence.close();
    connection.close();
  } finally {
    globalThis.fetch = originalFetch;
    globalThis.location = originalLocation;
    globalThis.WebSocket = originalSocket;
  }
});

test('presence retries stop after repeated ticket failures and show one actionable error', async () => {
  const originalFetch = globalThis.fetch;
  const originalTimer = globalThis.setTimeout;
  const timers = [];
  const errors = [];
  globalThis.setTimeout = callback => { timers.push(callback); return timers.length; };
  globalThis.fetch = async path => path === '/api/bootstrap'
    ? { ok: true, json: async () => ({ sessionToken: 'session' }) }
    : { ok: false, json: async () => ({ detail: 'offline' }) };
  try {
    const transport = new ServerTransport(message => errors.push(message));
    await transport.bootstrap();
    const presence = transport.connectPresence();
    for (let attempt = 0; attempt < 5; attempt += 1) {
      await new Promise(resolve => setImmediate(resolve));
      if (timers.length) timers.shift()();
    }
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(errors.length, 1);
    assert.match(errors[0], /E_CONNECTION/);
    assert.equal(timers.length, 0);
    presence.close();
  } finally {
    globalThis.fetch = originalFetch;
    globalThis.setTimeout = originalTimer;
  }
});

test('layout requests send the supplied revision and decode structured conflicts', async t => {
  const requests = [];
  t.mock.method(globalThis, 'fetch', async (path, { method, body }) => {
    requests.push({ path, method, body: JSON.parse(body) });
    if (requests.length === 1) return { ok: true, json: async () => ({ revision: 'next' }) };
    return { ok: false, status: 409, json: async () => ({ detail: {
      code: 'layout_conflict', message: 'The layout changed.', action: 'Reload this tab.', revision: 'current',
    } }) };
  });
  const transport = new ServerTransport();
  const settings = { workspaces: [] };
  assert.deepEqual(await transport.saveSettings(settings, 'old'), { revision: 'next' });
  const pane = { workspaceId: 'workspace', template: 'test-template', name: 'Big Bird 1' };
  await assert.rejects(transport.createLayoutPane(pane, 'next'), {
    status: 409, code: 'layout_conflict', message: 'The layout changed. Reload this tab. (layout_conflict)',
  });
  assert.deepEqual(requests, [
    { path: '/api/settings', method: 'PUT', body: { settings, revision: 'old' } },
    { path: '/api/panes', method: 'POST', body: { ...pane, revision: 'next' } },
  ]);
});
