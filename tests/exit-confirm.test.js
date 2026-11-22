import { test } from 'node:test';
import assert from 'node:assert/strict';
import { confirmExitNeeded } from '../static/exit-confirm.js';

test('asks by default for any pane placed in a workspace, including cmd', () => {
  const settings = { workspaces: [{ layout: { stopped: {} } }] };
  assert.equal(confirmExitNeeded(settings, [{ id: 'stopped', status: 'stopped' }]), true);
  assert.equal(confirmExitNeeded({ workspaces: [] }, [{ id: 'cmd', status: 'stopped' }]), false);
  assert.equal(confirmExitNeeded({ workspaces: [{ layout: { cmd: {} } }] }, [{ id: 'cmd', status: 'running' }]), true);
  assert.equal(confirmExitNeeded(settings, [{ id: 'closed', status: 'running' }]), false);
  assert.equal(confirmExitNeeded({ ...settings, confirmExit: false }, [{ id: 'stopped' }]), false);
  assert.equal(confirmExitNeeded(undefined, undefined), false);
});
