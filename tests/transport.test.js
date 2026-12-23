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
    assert.equal(connection.send('before socket'), false);
    await new Promise(resolve => setTimeout(resolve, 0));
    assert.equal(connection.send('open socket'), true);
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
    assert.equal(connection.send('after close'), false);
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

test('exhausted terminal ticket retries report startup unavailability without emitting quota events', async t => {
  const timers = [];
  const events = [];
  t.mock.method(globalThis, 'setTimeout', callback => {
    timers.push(callback);
    return timers.length;
  });
  t.mock.method(globalThis, 'fetch', async () => ({ ok: false, json: async () => ({ detail: 'offline' }) }));
  const transport = new ServerTransport(error => events.push(error));
  const connection = transport.connect('pending', () => {}, () => {}, () => {}, () => {},
    undefined, undefined, () => events.push('quota'), () => events.push('unavailable'));
  for (let attempt = 0; attempt < 5; attempt += 1) {
    await new Promise(resolve => setImmediate(resolve));
    if (timers.length) timers.shift()();
  }
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(events[0], 'unavailable');
  assert.match(events[1], /E_TERMINAL_CONNECTION/);
  assert.equal(events.length, 2);
  assert.equal(timers.length, 0);
  connection.close();
});

test('layout requests send the supplied revision and decode structured conflicts', async t => {
  const requests = [];
  t.mock.method(globalThis, 'fetch', async (path, { method, body }) => {
    requests.push({ path, method, body: JSON.parse(body) });
    if (requests.length === 1) return { ok: true, json: async () => ({ revision: 'next' }) };
    return { ok: false, status: 409, json: async () => ({ detail: {
      code: 'layout_conflict', message: 'The layout changed.', revision: 'current',
    } }) };
  });
  const transport = new ServerTransport();
  const settings = { workspaces: [] };
  assert.deepEqual(await transport.saveSettings(settings, 'old'), { revision: 'next' });
  const pane = { workspaceId: 'workspace', template: 'test-template', name: 'Big Bird 1' };
  await assert.rejects(transport.createLayoutPane(pane, 'next'), {
    status: 409, code: 'layout_conflict', message: 'The layout changed. Reload this page to get the current layout. (layout_conflict)',
  });
  assert.deepEqual(requests, [
    { path: '/api/settings', method: 'PUT', body: { settings, revision: 'old' } },
    { path: '/api/panes', method: 'POST', body: { ...pane, revision: 'next' } },
  ]);
});

test('layout errors preserve indented details and wrap long paths and retry text', async t => {
  const path = ['C:', 'TermGrid layouts', 'x'.repeat(180), 'layout.jsonc'].join('\\');
  t.mock.method(globalThis, 'fetch', async () => ({
    ok: false, status: 400, json: async () => ({ detail: `Invalid layout:\n\t${path}` }),
  }));
  const transport = new ServerTransport();
  await assert.rejects(transport.saveSettings({}, 'old'), error => {
    const [headline, ...details] = error.message.split('\n');
    assert.equal(headline, 'Invalid layout:');
    assert.ok(details.every(line => line.startsWith('\t') && line.length < 120));
    assert.equal(details.pop(), '\tRetry the action. (E_REQUEST)');
    assert.equal(details.map(line => line.slice(1)).join(''), path);
    return true;
  });
});

test('terminal reconnects with a fresh ticket, loses ownership, and stops retrying after exit', async t => {
  const tickets = [];
  const sockets = [];
  const retries = [];
  const ownership = [];
  const exits = [];
  const starts = [];
  const errors = [];
  t.mock.method(globalThis, 'setTimeout', (callback, delay) => {
    assert.equal(delay, 1000);
    retries.push(callback);
    return retries.length;
  });
  t.mock.method(globalThis, 'fetch', async (path, { body }) => {
    assert.equal(path, '/api/ws-ticket');
    tickets.push(JSON.parse(body));
    return { ok: true, json: async () => ({ ticket: `ticket-${tickets.length}` }) };
  });
  const location = globalThis.location;
  const WebSocket = globalThis.WebSocket;
  globalThis.location = { protocol: 'https:', host: 'localhost:8791' };
  globalThis.WebSocket = class {
    constructor(url) { this.url = url; this.listeners = {}; sockets.push(this); }
    addEventListener(type, callback) { this.listeners[type] = callback; }
    close() { this.listeners.close(); }
  };
  try {
    const transport = new ServerTransport(error => errors.push(error));
    transport.connect('pane/id', () => {}, () => {}, code => exits.push(code),
      value => ownership.push(value), undefined, () => starts.push(true));
    await new Promise(resolve => setImmediate(resolve));
    sockets[0].listeners.open();
    sockets[0].listeners.message({ data: '{"exit":0}' });
    sockets[0].listeners.message({ data: '{"started":true}' });
    sockets[0].close();
    assert.deepEqual(starts, [true]);
    assert.deepEqual(ownership, [false]);
    assert.equal(retries.length, 1);
    await retries.shift()();
    assert.deepEqual(tickets, [{ paneId: 'pane/id' }, { paneId: 'pane/id' }]);
    assert.equal(sockets[1].url, 'wss://localhost:8791/ws/term/pane%2Fid?ticket=ticket-2');
    sockets[1].listeners.open();
    sockets[1].listeners.message({ data: '{"exit":0}' });
    sockets[1].close();
    assert.deepEqual(ownership, [false, false]);
    assert.deepEqual(exits, [0, 0]);
    assert.deepEqual(retries, []);
    assert.deepEqual(errors, []);
  } finally {
    globalThis.location = location;
    globalThis.WebSocket = WebSocket;
  }
});

test('diagnostic requests use the authenticated transport', async t => {
  const report = { event: 'renderer_startup', pageId: '4751bdcad3147d2c', paneCount: 4,
    timestamp: '2026-11-30T00:14:00.000Z' };
  const fetch = t.mock.method(globalThis, 'fetch', async path => ({
    ok: true, json: async () => path === '/api/bootstrap' ? { sessionToken: 'session' } : { ok: true },
  }));
  const transport = new ServerTransport();
  await transport.bootstrap();
  await transport.reportDiagnostics(report);
  const [path, options] = fetch.mock.calls[1].arguments;
  assert.equal(path, '/api/diagnostics');
  assert.equal(options.method, 'POST');
  assert.equal(options.headers.get('X-Termgrid-Token'), 'session');
  assert.deepEqual(JSON.parse(options.body), report);
  assert.ok(options.signal instanceof AbortSignal);
});

test('idle and polling windows reload once without adopting another session token', async () => {
  const sessions = [];
  let current = 'first';
  for (const path of ['heartbeat', 'poll']) {
    const transport = new ServerTransport(assert.fail, team => sessions.push(team));
    transport.request = async url => {
      if (url === '/api/heartbeat') throw Object.assign(new Error('token expired'), {status: 403});
      return {sessionToken: current, managedTeam: 'Next'};
    };
    current = 'first';
    await transport.bootstrap();
    current = 'second';
    const refresh = () => path === 'heartbeat' ? transport.heartbeat('client') : transport.bootstrap();
    await assert.rejects(refresh(), /Session changed/);
    await assert.rejects(refresh(), /Session changed/);
    assert.equal(transport.token, 'first');
  }
  assert.deepEqual(sessions, ['Next', 'Next']);
});

test('planned handoff tolerates both outages and resumes warnings after a failed switch', async t => {
  const timers = [];
  const errors = [];
  t.mock.method(globalThis, 'setTimeout', callback => timers.push(callback));
  const transport = new ServerTransport(message => errors.push(message));
  transport.request = async () => { throw new Error('offline'); };
  transport.transitionPending = true;
  const presence = transport.connectPresence();
  async function tick() {
    await new Promise(resolve => setImmediate(resolve));
    await transport.checkHeartbeat('window');
    timers.shift()?.();
  }
  for (let i = 0; i < 8; i++) await tick();
  assert.deepEqual(errors, []);
  assert.equal(timers.length, 1);
  transport.transitionPending = false;
  for (let i = 0; i < 6; i++) await tick();
  assert.equal(errors.length, 2);
  presence.close();
});

test('persistent Builder alone adopts team credentials and ignores delayed bootstrap responses', async () => {
  let current = 'home';
  const transport = new ServerTransport(assert.fail, assert.fail);
  transport.keepBuilder = () => true;
  transport.request = async () => ({ sessionToken: current, workspaceInstance: 'window' });
  await transport.bootstrap();
  let finish;
  const request = transport.request;
  transport.request = () => new Promise(resolve => { finish = resolve; });
  const delayed = transport.bootstrap();
  transport.request = request;
  for (const next of ['first', 'second', 'home-again']) {
    current = next;
    await assert.rejects(transport.bootstrap(), /previous team/);
    assert.notEqual(transport.token, next);
    await transport.bootstrap(undefined, true);
    assert.equal(transport.token, next);
    assert.equal(transport.sessionChanged, false);
  }
  finish({ sessionToken: 'home', workspaceInstance: 'window' });
  await assert.rejects(delayed, /previous team/);
  assert.equal(transport.token, 'home-again');
});
