import { test } from 'node:test';
import assert from 'node:assert/strict';
import { confirmExitNeeded, paneExitMessage } from '../static/exit-confirm.js';

test('asks by default for any pane placed in a workspace, including cmd', () => {
  const settings = { workspaces: [{ layout: { stopped: {} } }] };
  assert.equal(confirmExitNeeded(settings, [{ id: 'stopped', status: 'stopped' }]), true);
  assert.equal(confirmExitNeeded({ workspaces: [] }, [{ id: 'cmd', status: 'stopped' }]), false);
  assert.equal(confirmExitNeeded({ workspaces: [{ layout: { cmd: {} } }] }, [{ id: 'cmd', status: 'running' }]), true);
  assert.equal(confirmExitNeeded(settings, [{ id: 'closed', status: 'running' }]), false);
  assert.equal(confirmExitNeeded({ ...settings, confirmExit: false }, [{ id: 'stopped' }]), false);
  assert.equal(confirmExitNeeded(undefined, undefined), false);
});

test('interrupts get a neutral restart hint and other exits retain diagnostics', () => {
  for (const code of [130, 3221225786, -1073741510]) {
    assert.equal(paneExitMessage(code), '\r\n\x1b[0mStopped by Ctrl+C. Use Restart in the header.\r\n');
  }
  for (const code of [0, 1, 3221225477]) {
    assert.ok(paneExitMessage(code).includes('Process exited (code ' + code + ')'));
  }
});
