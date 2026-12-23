import test from 'node:test';
import assert from 'node:assert/strict';

import {
  candidate,
  initialState,
  openSavedTeam,
  draftData,
  resumeDraft,
  hierarchy,
  CUSTOM,
  FLAT,
  HUMAN_MANAGER,
  AGREEMENT_TAB,
  PAGE,
} from '../static/team-model.js';
import { append, duplicate, roster, pasteRows, useTrio } from '../static/team-roster.js';
import { changeManager, detachReports, editGroup, undoChart } from '../static/team-reporting.js';
import { arrange, resetSeats } from '../static/team-layout.js';
import { TeamWizard, DraftStore } from '../static/team-wizard.js';
import { list, finish } from '../static/team-launch.js';

test('delete only the displayed draft and hide both draft actions', () => {
  let value = JSON.stringify({ rows: [], seats: [], team: 'First' });
  const drafts = new DraftStore(() => ({
    getItem: () => value,
    removeItem: () => { value = null; },
  }));
  const open = () => new TeamWizard(wizard(), {}, false, null, drafts);
  const stale = open();
  assert.match(list(stale.state), /Delete draft/);
  value = JSON.stringify({ rows: [], seats: [], team: 'Second' });
  assert.throws(() => stale.deleteDraft(), /Could not delete/);
  assert.equal(drafts.read().team, 'Second');
  const current = open();
  current.deleteDraft();
  assert.equal(value, null);
  assert.doesNotMatch(list(current.state), /Resume draft|Delete draft/);
});

function wizard(directory = { teams: {}, agents: {} }) {
  const efforts = { codex: ['medium'], claude: ['high'], agy: [] };
  return initialState({ directory, revision: 'v1', efforts }, {}, null, false);
}

test('rosters omit the runtime selector and discard obsolete draft fields', () => {
  const state = trio();
  state.rows[0].runtime = 'managed';
  assert.ok(!('runtime' in duplicate(state.rows[0])));
  assert.ok(!('runtime' in draftData(state).rows[0]));
  assert.equal(state.rows[0].runtime, 'managed');
  const directory = candidate(state).directory;
  for (const agent of Object.values(directory.agents)) assert.ok(!('runtime' in agent));
  const editor = wizard(directory);
  openSavedTeam(editor, 'Trio');
  for (const form of [state, editor]) {
    const markup = roster({ ...form, detected: {} });
    assert.doesNotMatch(markup, /runtime|legacy/i);
    assert.equal(markup.includes('Availability'), form === editor);
  }
});

test('wizard starts on the correct page and preserves draft reporting values', () => {
  const state = wizard();
  assert.equal(state.page, PAGE.SAVED);
  assert.equal(state.tab, AGREEMENT_TAB);
  assert.equal(state.leader, FLAT);
  const saved = wizard(candidate(trio()).directory);
  assert.equal(saved.page, PAGE.SAVED);
  openSavedTeam(saved, 'Trio');
  assert.equal(saved.page, PAGE.MEMBERS);
  const legacy = { ...draftData(saved), leader: -2 };
  const resumed = initialState(saved, {}, legacy, false);
  resumeDraft(resumed);
  assert.equal(resumed.leader, CUSTOM);
  assert.equal(hierarchy(resumed).manager(0), HUMAN_MANAGER);
});

function assignTrioRoles(state) {
  useTrio(state);
  assert.deepEqual(state.rows.map(row => row.title), ['', '', '']);
  state.rows.forEach((row, i) => { row.title = ['Reviewer', 'Artist', 'Architect'][i]; });
}

function trio() {
  const state = wizard();
  assignTrioRoles(state);
  resetSeats(state);
  return state;
}

test('renames survive drafts, preserve settings and reject registered names', () => {
  const directory = candidate(trio()).directory;
  directory.agents.Claude.status = 'on_leave';
  directory.agents.Taken = {ai: 'codex'};
  const state = wizard(directory);
  openSavedTeam(state, 'Trio');
  assert.match(roster({...state, activeTeams: ['Trio']}), /aria-label="Name 1" disabled/);
  state.rows[0].name = 'taken';
  assert.throws(() => candidate(state), /reserved/);
  state.rows[0].name = 'NewLead';
  const resumed = wizard(directory);
  resumed.draft = draftData(state);
  resumeDraft(resumed);
  const result = candidate(resumed);
  assert.deepEqual({...result.renames}, {Claude: 'NewLead'});
  assert.deepEqual(result.directory.agents.NewLead, directory.agents.Claude);
  assert.ok(!('Claude' in result.directory.agents));
  assert.ok('Claude' in directory.agents);
});

test('failed spreadsheet paste leaves all existing rows intact and uses server effort choices', () => {
  const state = wizard();
  const before = structuredClone(state.rows);
  assert.throws(() => pasteRows(state, 0, 'Jo\tClaude\t\thigh\tLead\nPat\tCodex\t\thigh\tBuilder'), /row 2/);
  assert.deepEqual(state.rows, before);
  pasteRows(state, 0, 'Jo\tClaude\t\thigh\tLead\nPat\tCodex\t\tmedium\tBuilder');
  assert.equal(state.rows[1].effort, 'medium');
});

test('preview allocates stable IDs without changing the editor or saved directory', () => {
  const directory = JSON.parse(JSON.stringify(candidate(trio()).directory));
  directory.teams.Trio.agreement = 'Keep weekly reviews.';
  directory.teams.Trio.members.Claude.instructionSource = 'custom';
  directory.teams.Trio.members.Claude.instructions = 'Check the release.';
  const state = wizard(directory);
  openSavedTeam(state, 'Trio');
  append(state, { ...duplicate(state.rows[0]), name: 'Pat' });
  const before = structuredClone(state);
  const first = candidate(state);
  assert.deepEqual(first, candidate(state));
  const team = first.directory.teams.Trio;
  assert.equal(team.order.at(-1), 'Pat');
  assert.equal(team.agreement, 'Keep weekly reviews.');
  assert.equal(team.members.Claude.instructions, 'Check the release.');
  assert.deepEqual(state, before);
});

test('generated and custom instructions round-trip separately', () => {
  const state = trio();
  state.rows[1].instructions = 'Review only.';
  const directory = candidate(state).directory;
  assert.equal(directory.teams.Trio.members.Agy.instructionSource, 'custom');
  assert.equal(directory.teams.Trio.members.Claude.instructionSource, 'generated');
  const editor = wizard(directory);
  openSavedTeam(editor, 'Trio');
  assert.deepEqual(candidate(editor).directory.teams.Trio.members, directory.teams.Trio.members);
});

test('reparenting rejects cycles, preserves custom instructions and supports undo', () => {
  const state = trio();
  state.rows[1].instructions = 'Keep this text.';
  changeManager(state, CUSTOM, 1, 0);
  changeManager(state, CUSTOM, 2, 1);
  assert.deepEqual(hierarchy(state).branch(0), [0, 1, 2]);
  assert.throws(() => changeManager(state, CUSTOM, 0, 2), /own group/);
  undoChart(state);
  assert.equal(hierarchy(state).manager(2), HUMAN_MANAGER);
  assert.equal(candidate(state).directory.teams.Trio.members.Agy.instructions, 'Keep this text.');
});

test('a rejected placement restores the previous layout and leaves undo history intact', async () => {
  const state = trio();
  state.preview = state.rows.map((row, i) => ({
    name: row.name,
    workspace: 'AI',
    rect: { x: i * 4, y: 0, w: 4, h: 12 },
  }));
  await arrange(state, 'swap', 0, null, async () => {});
  await assert.rejects(
    arrange(state, 'place', 0, { x: -1 }, async () => {
      throw new Error('outside grid');
    }),
    /outside grid/,
  );
  assert.deepEqual(state.seats, [0, 1, 2]);
  assert.equal(state.history.length, 0);
  assert.ok(state.rows.every((row) => !row.position));
  assert.equal(state.swap, 0);
});

test('a stale saved-team draft cannot overwrite a new directory revision', () => {
  const state = wizard(candidate(trio()).directory);
  openSavedTeam(state, 'Trio');
  const reopened = wizard(state.directory);
  reopened.draft = draftData(state);
  reopened.revision = 'v2';
  assert.throws(() => resumeDraft(reopened), /changed since/);
  assert.equal(reopened.editingName, null);
});

test('saving an active team offers a reviewed stop instead of a duplicate launch', () => {
  const html = finish({ team: 'Trio', activeTeam: 'Trio' });
  assert.match(html, /Stop team/);
  assert.doesNotMatch(html, /data-do="launch"/);
});

test('saved teams and launch controls omit project actions and labels', () => {
  const state = wizard(candidate(trio()).directory);
  for (const standalone of [false, true]) {
    assert.doesNotMatch(list({ ...state, standalone }), /project/i);
    const ready = { standalone, team: 'Trio', rows: [{}], preview: [], path: 'teams.jsonc' };
    const html = finish(ready);
    assert.doesNotMatch(html, /project/i);
    assert.match(html, standalone ? />Deploy</ : />Launch team</);
    if (!standalone) assert.match(finish({ ...ready, activeTeam: 'Second' }), />Switch team</);
  }
});

test('the saved team list offers stop and switch in the current window', () => {
  const state = wizard(candidate(trio()).directory);
  state.activeTeam = 'Second';
  assert.match(list(state), /Deploy/);
  state.activeTeam = 'Trio';
  assert.match(list(state), /Stop team/);
  assert.match(list(state), /Running here/);
  assert.doesNotMatch(list(state), /Open team controls|Open running team/);
});

function wizardController(post, directory = { teams: {}, agents: {} }) {
  let value = null;
  const storage = {
    getItem: () => value,
    setItem: (_, next) => {
      value = next;
    },
    removeItem: () => {
      value = null;
    },
  };
  const drafts = new DraftStore(() => storage);
  const create = () => new TeamWizard({ directory, revision: 'v1' }, {}, false, post, drafts);
  return { create, drafts };
}

test('navigation rejects skipped setup and preserves state on failed preview', async () => {
  const { create } = wizardController(async () => {
    throw new Error('invalid layout');
  });
  const wizard = create();
  wizard.start();
  assignTrioRoles(wizard.state);
  const before = structuredClone(wizard.state);
  await assert.rejects(wizard.goTo(PAGE.LAYOUT), /available setup step/);
  await assert.rejects(wizard.advance(), /invalid layout/);
  assert.deepEqual(wizard.state, before);
});

test('cancelled edit keeps layout open and approval is bound to the reviewed payload', async () => {
  const calls = [];
  const review = { affectedTeams: ['Trio'], fingerprint: 'reviewed' };
  const { create } = wizardController(async (route, payload) => {
    calls.push([route, structuredClone(payload)]);
    if (route === '/preview') return { members: [] };
    return payload.confirm ? { path: 'fixture' } : review;
  }, candidate(trio()).directory);
  const wizard = create();
  wizard.edit(0);
  await wizard.goTo(PAGE.LAYOUT);
  await wizard.advance(() => false);
  assert.equal(wizard.state.page, PAGE.LAYOUT);
  assert.equal(calls.length, 2);
  await wizard.advance(() => true);
  assert.equal(wizard.state.page, PAGE.COMPLETE);
  assert.deepEqual(calls[3][1].confirm, review);
  assert.equal(wizard.state.path, 'fixture');
});

test('resuming a draft cannot overwrite or delete another window’s newer draft', async () => {
  const { create, drafts } = wizardController(async () => ({ members: [], path: 'fixture' }));
  const first = create();
  assignTrioRoles(first.state);
  first.saveDraft();
  const resumed = create();
  resumed.resume();
  resumed.state.rows[0].title = 'Tester';
  assert.equal(resumed.state.draft.rows[0].title, 'Reviewer');
  const other = create();
  other.state.team = 'New draft';
  other.saveDraft(() => true);
  assert.equal(
    resumed.saveDraft(() => false),
    false,
  );
  for (let i = 0; i < 4; i++) await resumed.advance();
  assert.equal(resumed.state.page, PAGE.COMPLETE);
  assert.equal(drafts.read().team, 'New draft');
});

test('teams on leave stay editable without launch controls', () => {
  const state = wizard(candidate(trio()).directory);
  for (const agent of Object.values(state.directory.agents)) agent.status = 'on_leave';
  assert.match(list(state), /All members on leave/);
  assert.doesNotMatch(list(state), /data-do="launch"/);
  assert.match(finish({team: 'Trio', rows: Object.values(state.directory.agents)}), /All members on leave/);
});

test('team switches preserve dirty edits in this tab without touching the shared draft', () => {
  const saved = new Map();
  const tab = {
    setItem: (key, value) => saved.set(key, value),
    getItem: (key) => saved.get(key),
    removeItem: (key) => saved.delete(key),
  };
  const shared = { read: () => draftData(trio()) };
  const open = () => new TeamWizard(wizard(), {}, false, null, shared);
  const before = open();
  assert.equal(before.checkpoint(tab), false);
  Object.assign(before.state, { team: 'Unsaved', dirty: true });
  assert.equal(before.checkpoint(tab), true);
  const after = open();
  assert.equal(after.restoreCheckpoint(tab), true);
  assert.equal(after.state.team, 'Unsaved');
  assert.equal(after.state.dirty, true);
  assert.equal(after.state.resumed, false);
  assert.deepEqual(after.state.draft, shared.read());
  assert.equal(open().restoreCheckpoint(tab), false);
});

test('CLI defaults refresh without becoming overrides in drafts or saved teams', () => {
  const state = trio();
  state.detected.defaults = { codex: { model: 'auto"model', effort: 'medium' } };
  assert.match(roster(state), /value="auto&quot;model"/);
  assert.match(roster(state), /value="" selected>Default \(medium\)/);
  assert.equal(draftData(state).rows[2].model, '');
  const saved = candidate(state).directory;
  assert.deepEqual(saved.agents.Codex, { ai: 'codex' });
  const editor = wizard(saved);
  openSavedTeam(editor, 'Trio');
  editor.detected.defaults = { codex: { model: 'new-default', effort: 'high' } };
  assert.match(roster(editor), /value="new-default"/);
  Object.assign(editor.rows[2], { model: 'manual', effort: 'medium' });
  assert.match(roster(editor), /value="manual"/);
  assert.deepEqual(candidate(editor).directory.agents.Codex, { ai: 'codex', model: 'manual', effort: 'medium' });
});

test('nested groups survive drafts and edits without adding seats or allowing cycles', () => {
  const state = trio();
  append(state, { ...duplicate(state.rows[0]), name: 'Iris' });
  changeManager(state, CUSTOM);
  editGroup(state, 'createGroup', NaN, [0, 1], 'Engineering');
  editGroup(state, 'createGroup', NaN, [2, 3], 'Quality');
  changeManager(state, CUSTOM, -4, -3);
  assert.throws(() => changeManager(state, CUSTOM, -3, 2), /cannot report/);
  assert.throws(() => editGroup(state, 'renameGroup', -4, [], 'engineering'), /unique/);
  assert.deepEqual(state.seats, [0, 1, 2, 3]);
  const saved = candidate(state).directory;
  assert.equal(saved.teams.Trio.groups.Quality.reportsTo, 'Engineering');
  const reopened = wizard(saved);
  openSavedTeam(reopened, 'Trio');
  assert.deepEqual(candidate(reopened).directory, saved);
  const resumed = wizard();
  resumed.draft = draftData(state);
  resumeDraft(resumed);
  editGroup(resumed, 'renameGroup', -3, [], 'Delivery');
  assert.equal(candidate(resumed).directory.teams.Trio.groups.Quality.reportsTo, 'Delivery');
  editGroup(resumed, 'ungroup', -3);
  assert.equal(hierarchy(resumed).manager(-4), HUMAN_MANAGER);
  undoChart(resumed);
  undoChart(resumed);
  assert.deepEqual(candidate(resumed).directory, saved);
});

test('sideways drag releases both reporting directions but keeps group members together', () => {
  const state = trio();
  append(state, { ...duplicate(state.rows[0]), name: 'Iris' });
  append(state, { ...duplicate(state.rows[0]), name: 'Nova' });
  changeManager(state, CUSTOM);
  editGroup(state, 'createGroup', undefined, [0, 1], 'Engineering', 4);
  editGroup(state, 'createGroup', undefined, [2, 3], 'Quality', -3);
  const chart = () => hierarchy(state).nodes().map(hierarchy(state).manager);
  const before = chart();
  detachReports(state, -3);
  assert.deepEqual(chart(), [-3, -3, -4, -4, -1, -1, -1]);
  undoChart(state);
  assert.deepEqual(chart(), before);
  changeManager(state, CUSTOM, -4, 0);
  detachReports(state, 0);
  assert.deepEqual(chart(), [-1, -3, -4, -4, -1, 4, -1]);
  assert.throws(() => editGroup(state, 'createGroup', undefined, [0, 4], 'Review', 1), /cannot report/);
});
test('saved team edits keep the original key for review and preserve meeting space in drafts', () => {
  const state = wizard(candidate(trio()).directory);
  openSavedTeam(state, 'Trio');
  assert.match(roster({...state, detected: {}}), /data-field="team" value="Trio"[\s\S]*Meeting space/);
  state.team = 'Quartet';
  state.meetingSpace = 'Commons';
  const payload = candidate(state);
  assert.equal(payload.newName, 'Quartet');
  assert.equal(payload.directory.teams.Trio.meetingSpace, 'Commons');
  assert.equal(draftData(state).meetingSpace, 'Commons');
});

test('workspace rename keeps panes together, rejects collisions and undoes imported settings', async () => {
  const state = trio();
  state.preview = state.rows.map((row, x) => ({
    name: row.name, workspace: x === 2 ? 'Other' : 'AI', rect: { x, y: 0, w: 1, h: 1 },
  }));
  const imported = state.imported = { workspaces: [{ workspace: 'AI' }], shells: [{ position: { workspace: 'AI' } }] };
  const rename = workspace => arrange(state, 'renameWorkspace', 0, { workspace }, async () => {});
  await assert.rejects(rename(' other '), /unique/);
  await assert.rejects(rename(' '), /name/);
  await rename(' Dev ');
  assert.deepEqual(state.rows.map(r => r.position.workspace), ['Dev', 'Dev', 'Other']);
  assert.equal(state.imported.workspaces[0].workspace, 'Dev');
  assert.equal(state.imported.shells[0].position.workspace, 'Dev');
  await arrange(state, 'undo', 0, null, async () => {});
  assert.equal(state.imported, imported);
  assert.equal(imported.workspaces[0].workspace, 'AI');
  assert.equal(state.history.length, 0);
  assert.ok(state.rows.every(r => !r.position));
});
