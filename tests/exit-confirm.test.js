import { test } from 'node:test';
import assert from 'node:assert/strict';
import { confirmExitNeeded } from '../static/exit-confirm.js';

test('asks by default for any open agent pane, including stopped ones, but not for the cmd pane alone', () => {
  const settings = { workspaces: [{ layout: { stopped: {} } }] };
  assert.equal(confirmExitNeeded(settings, [{ id: 'stopped', status: 'stopped' }]), true);
  assert.equal(confirmExitNeeded({ workspaces: [] }, [{ id: 'launcher', status: 'stopped' }]), false);
  assert.equal(confirmExitNeeded({ workspaces: [{ layout: { launcher: {} } }] }, [{ id: 'launcher', status: 'running' }]), false);
  assert.equal(confirmExitNeeded(settings, [{ id: 'closed', status: 'running' }]), false);
  assert.equal(confirmExitNeeded({ ...settings, confirmExit: false }, [{ id: 'stopped' }]), false);
  assert.equal(confirmExitNeeded(undefined, undefined), false);
});
