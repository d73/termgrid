import {validModel} from './team-choices.js';
// Wizard data and serialization. No DOM operations or requests.
export function validJobTitle(title) {
  return typeof title === 'string' && /^[A-Za-z][A-Za-z0-9_-]*$/.test(title) &&
    !/^(rules|worker[1-8]|con|prn|aux|nul|com[1-9]|lpt[1-9])$/i.test(title);
}

const agreements = {
  'Software development':
    'Agree on scope before starting. Keep changes focused and review each change before handoff.\n\nReport what changed, how you tested it and any open questions. Escalate blockers early. Mark work complete only after verification.',
  'General purpose':
    'Confirm the desired outcome with your manager. Agree on responsibilities and deadlines.\n\nShare progress, flag blockers and hand off results for review. Confirm remaining questions before closing the work.',
  Blank: '',
};
const blank = (name = '', ai = 'codex', title = '') => ({ name, ai, title, model: '', effort: '' });
const draftKey = 'termgrid.buildTeam.v1';
export { agreements, blank, draftKey };
export const PAGE = Object.freeze({
  SAVED: -1,
  MEMBERS: 0,
  REPORTING: 1,
  INSTRUCTIONS: 2,
  LAYOUT: 3,
  COMPLETE: 4,
});

// Keep the numeric values used by existing drafts and DOM controls.
export const FLAT = -1;
export const CUSTOM = -2;
export const HUMAN_MANAGER = -1;
export const AGREEMENT_TAB = -1;

export function initialState(snapshot, detected, draft, build) {
  const { directory } = snapshot;
  const saved = Object.keys(directory.teams);
  const owners = new Map(saved.flatMap((n) => Object.keys(directory.teams[n].members).map((agent) => [agent, n])));
  const template = Object.keys(agreements)[0];
  return {
    ...snapshot,
    detected,
    draft,
    saved,
    owners,
    template,
    agreement: agreements[template],
    page: build ? PAGE.MEMBERS : PAGE.SAVED,
    editingName: null,
    manual: false,
    imported: null,
    receipt: null,
    history: [],
    chartHistory: [],
    groups: [],
    rows: [blank()],
    team: '',
    leader: FLAT,
    seats: [],
    tab: AGREEMENT_TAB,
    swap: null,
    preview: [],
    path: '',
    dirty: false,
    resumed: false,
  };
}

// Agent indices are nonnegative. Group IDs stay below the two legacy sentinels.
export function hierarchy({ rows, leader, groups = [] }) {
  const byId = new Map(groups.map((g) => [g.id, g]));
  const node = (i) => rows[i] ?? byId.get(i);
  const manager = (i) => {
    if (leader === CUSTOM) return node(i).manager ?? HUMAN_MANAGER;
    return leader === FLAT || leader === i ? HUMAN_MANAGER : leader;
  };
  const indices = () => [...rows.keys()];
  const nodes = () => [...indices(), ...byId.keys()];
  const children = (i) => nodes().filter((j) => manager(j) === i);
  const branch = (i) => [i, ...children(i).flatMap(branch)];
  const ordered = () => children(HUMAN_MANAGER).flatMap(branch).filter((i) => i >= 0);
  return { node, nodes, manager, indices, children, branch, ordered };
}

export function clearHistory(state) {
  state.history.length = 0;
  state.chartHistory.length = 0;
  state.swap = null;
}

export function responsibilities(state, i) {
  const row = state.rows[i];
  return row.instructions ?? state.preview.find((p) => p.name === row.name)?.responsibilities ?? '';
}

export function assigned(name, owner) {
  return `${name} belongs to ${owner}. Choose a new name.`;
}

function agentSettings(row, existing) {
  const settings = { ai: row.ai };
  if (row.existing && (row.status === 'on_leave' || existing.status === 'active')) {
    settings.status = row.status || 'active';
  }
  if (row.model.trim()) settings.model = row.model.trim();
  if (row.effort) settings.effort = row.effort;
  return settings;
}

export function candidate(state) {
  const { team, editingName, saved, directory, owners, revision, receipt, agreement, imported, seats } = state;
  const { node, manager, indices } = hierarchy(state);
  const parentName = (i) => node(manager(i))?.name ?? null;
  // Allocate pane IDs on copies so previews cannot mutate the editor.
  const rows = state.rows.map((row) => ({ ...row }));
  const name = team.trim();
  if (!name) throw new Error('Enter a team name.');
  if (name !== editingName && saved.some((n) => n.toLowerCase() === name.toLowerCase()))
    throw new Error('Choose a unique team name.');
  if (!rows.length) throw new Error('Add at least one member.');
  const next = { ...directory, agents: Object.assign(Object.create(null), directory.agents) };
  const registered = new Map(
    Object.keys(directory.agents).map((agent) => [agent.normalize('NFKC').toLowerCase(), agent]),
  );
  const members = Object.create(null);
  const usedNames = new Map();
  const renames = Object.create(null);
  for (const [i, row] of rows.entries()) {
    if (!row.ai) throw new Error('Choose an AI for member ' + (i + 1) + '.');
    if (state.detected.catalog && !validModel(state.detected,row))
      throw new Error('Choose a Gemini model for ' + (row.name || 'member ' + (i+1)) + ' or select another AI.');
    if (!row.name || !row.title.trim()) throw new Error(`Enter a name and job title for member ${i + 1}.`);
    if (!validJobTitle(row.title.trim())) {
      throw new Error(
        `Check the job title for ${row.name}. Use a single role without spaces. Rules, Worker1–Worker8 and Windows device names are reserved.`,
      );
    }
    const key = row.name.normalize('NFKC').toLowerCase();
    if (usedNames.has(key))
      throw new Error(
        `Names ${usedNames.get(key)} and ${row.name} conflict. Choose a different name for member ${i + 1}.`,
      );
    usedNames.set(key, row.name);
    const existing = registered.get(key);
    const owner = owners.get(existing);
    if (owner && owner !== editingName) throw new Error(assigned(existing, owner));
    const source = row.existing ? row.originalName : null;
    if (existing && existing !== source) throw new Error(`${existing} is reserved. Choose a new name.`);
    const previous = source && editingName && directory.teams[editingName].members[source];
    if (row.existing && !previous) throw new Error('Reopen the saved team to edit this agent.');
    if (source && source !== row.name) {
      renames[source] = row.name;
      delete next.agents[source];
    }
    next.agents[row.name] = agentSettings(row, directory.agents[source]);
    const member = { jobTitle: row.title.trim() };
    if (manager(i) !== HUMAN_MANAGER || !previous || 'reportsTo' in previous)
      member.reportsTo = parentName(i);
    if (row.instructions === undefined) member.instructionSource = 'generated';
    else if (row.instructions || !previous || 'instructions' in previous || previous.instructionSource) {
      member.instructions = row.instructions;
      member.instructionSource = 'custom';
    }
    members[row.name] = member;
  }
  const order = (seats.length ? seats : indices()).map((i) => rows[i].name);
  const original = editingName && directory.teams[editingName];
  const profile = { members };
  const meetingSpace = state.meetingSpace?.trim() ?? state.setup?.meetingSpace ?? original?.meetingSpace;
  if (meetingSpace === '') throw new Error('Enter a meeting space name.');
  if (meetingSpace) profile.meetingSpace = meetingSpace;
  if (original?.profileId) profile.profileId = original.profileId;
  if (state.groups?.length) {
    profile.groups = Object.fromEntries(state.groups.map((g) => [g.name, { reportsTo: parentName(g.id) }]));
  }
  if (imported) {
    profile.imported = imported;
    profile.paneIds = Object.fromEntries(rows.map((r) => [r.name, r.id]));
  }
  if (!original || original.order || order.some((n, i) => n !== rows[i].name)) profile.order = order;
  if (!original || agreement || 'agreement' in original) profile.agreement = agreement;
  if (rows.some((row) => row.position))
    profile.positions = Object.fromEntries(rows.map((r) => [r.name, r.position]));
  if (original) {
    const used = new Set(rows.map((r) => r.id));
    let id = 1;
    for (const row of rows.filter((r) => !r.id)) {
      while (used.has('member-' + id)) id++;
      row.id = 'member-' + id++;
    }
    if (original.paneIds || seats.some((j, i) => rows[j].id !== 'member-' + (i + 1)))
      profile.paneIds = Object.fromEntries(rows.map((r) => [r.name, r.id]));
  }
  next.teams = { ...next.teams, [editingName || name]: profile };
  return { name: editingName || name, directory: next, revision, receipt,
    ...(Object.keys(renames).length ? { renames } : {}),
    ...(editingName && editingName !== name ? { newName: name } : {}) };
}

export function openSavedTeam(state, team) {
  const { directory } = state;
  const original = directory.teams[team],
    names = Object.keys(original.members);
  const imported = original.imported ?? null;
  const order = original.order || names;
  const seats = order.map((n) => names.indexOf(n));
  const agreement = original.agreement ?? '';
  const template = Object.keys(agreements).find((t) => agreements[t] === agreement) || 'Blank';
  const groups = Object.keys(original.groups ?? {}).map((name, i) => ({ name, id: -3 - i }));
  const parent = (name) => groups.find((g) => g.name === name)?.id ?? names.indexOf(name);
  for (const g of groups) g.manager = parent(original.groups[g.name].reportsTo);
  const rows = names.map((name) => {
    const m = original.members[name],
      agent = directory.agents[name];
    return {
      ...blank(name, agent.ai, m.jobTitle),
      existing: true,
      originalName: name,
      status: agent.status || 'active',
      model: agent.model || '',
      effort: agent.effort || '',
      manager: parent(m.reportsTo),
      instructions:
        m.instructionSource === 'generated'
          ? undefined
          : (m.instructions ?? ''),
      position: original.positions?.[name],
      id: original.paneIds?.[name] ?? 'member-' + (order.indexOf(name) + 1),
    };
  });
  Object.assign(state, {
    rows,
    groups,
    team,
    editingName: team,
    meetingSpace: original.meetingSpace,
    imported,
    seats,
    agreement,
    template,
    leader: CUSTOM,
    manual: true,
    page: PAGE.MEMBERS,
  });
  const { children } = hierarchy(state);
  if (groups.length) return;
  const roots = children(HUMAN_MANAGER);
  if (roots.length === rows.length) state.leader = FLAT;
  else if (roots.length === 1 && children(roots[0]).length === rows.length - 1) state.leader = roots[0];
}

export function draftData({
  meetingSpace,
  setup,
  revision,
  rows,
  groups = [],
  team,
  leader,
  seats,
  agreement,
  template,
  editingName = null,
  manual = false,
  imported = null,
  receipt = null,
}) {
  // Old drafts can contain retired controls. Save and restore only editable member data and stable IDs.
  const fields = new Set([
    'id', 'name', 'originalName', 'ai', 'title', 'model', 'effort', 'existing', 'status', 'manager', 'instructions', 'position',
  ]);
  const members = rows.map((row) => Object.fromEntries(Object.entries(row).filter(([key]) => fields.has(key))));
  return { ...(setup ? {setup: structuredClone(setup)} : {}), meetingSpace, revision, rows: members, groups, team, leader, seats, agreement, template, editingName, manual, imported, receipt };
}

export function resumeDraft(state) {
  const { revision, draft, directory } = state;
  if (draft.editingName && revision !== draft.revision)
    throw new Error('This team changed since the draft. Open the saved team to review it.');
  const values = structuredClone(draftData(draft));
  delete values.revision;
  Object.assign(state, values, { setup: values.setup, page: PAGE.MEMBERS, resumed: true });
  for (const row of state.rows.filter((r) => r.existing)) {
    row.originalName ??= row.name;
    const agent = directory.agents[row.originalName];
    if (!state.editingName || !agent || agent.status === 'retired') row.existing = false;
  }
}
