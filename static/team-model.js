// Wizard data and serialization. No DOM operations or requests.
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
    page: build || (!saved.length && !Object.keys(directory.agents).length && !draft) ? PAGE.MEMBERS : PAGE.SAVED,
    editingName: null,
    manual: false,
    imported: null,
    receipt: null,
    history: [],
    chartHistory: [],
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

export function hierarchy({ rows, leader }) {
  const manager = (i) => {
    if (leader === CUSTOM) return rows[i].manager ?? HUMAN_MANAGER;
    return leader === FLAT || leader === i ? HUMAN_MANAGER : leader;
  };
  const indices = () => [...rows.keys()];
  const children = (i) => indices().filter((j) => manager(j) === i);
  const branch = (i) => [i, ...children(i).flatMap(branch)];
  const ordered = () => children(HUMAN_MANAGER).flatMap(branch);
  return { manager, indices, children, branch, ordered };
}

export function clearHistory(state) {
  state.history.length = 0;
  state.chartHistory.length = 0;
  state.swap = null;
}

export function responsibilities(state, i) {
  const { team, rows } = state;
  const { manager, children } = hierarchy(state);
  const row = rows[i];
  return (
    row.instructions ??
    (children(i).length && manager(i) === HUMAN_MANAGER
      ? 'Coordinate requests, assign work, review results and report completion to the human manager.'
      : `Carry out the work of the ${row.title} on ${team.trim()}. Confirm scope, report blockers and hand off results to ${manager(i) === HUMAN_MANAGER ? 'the human manager' : rows[manager(i)].name}.`)
  );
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
  const { manager, indices } = hierarchy(state);
  // Allocate pane IDs on copies so previews cannot mutate the editor.
  const rows = state.rows.map((row) => ({ ...row }));
  const name = team.trim();
  if (!name) throw new Error('Enter a team name.');
  if (!editingName && saved.some((n) => n.toLowerCase() === name.toLowerCase()))
    throw new Error('Choose a unique team name.');
  if (!rows.length) throw new Error('Add at least one member.');
  const next = { ...directory, agents: Object.assign(Object.create(null), directory.agents) };
  const registered = new Map(
    Object.keys(directory.agents).map((agent) => [agent.normalize('NFKC').toLowerCase(), agent]),
  );
  const members = Object.create(null);
  const usedNames = new Map();
  for (const [i, row] of rows.entries()) {
    if (!row.name || !row.title.trim()) throw new Error(`Enter a name and job title for member ${i + 1}.`);
    if (!/^[A-Za-z][A-Za-z0-9_-]*$/.test(row.title.trim()) || /^(rules|worker[1-8])$/i.test(row.title.trim())) {
      throw new Error(
        `Check the job title for ${row.name}. Use a role like Reviewer or Team_Lead. Rules and Worker1–Worker8 are reserved.`,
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
    if (existing && !row.existing) throw new Error(`${existing} is reserved. Choose a new name.`);
    const previous = row.existing && editingName && directory.teams[editingName].members[row.name];
    if (row.existing && !previous) throw new Error('Use a new agent name.');
    next.agents[row.name] = agentSettings(row, directory.agents[row.name]);
    const member = { jobTitle: row.title.trim() };
    if (manager(i) !== HUMAN_MANAGER || !previous || 'reportsTo' in previous)
      member.reportsTo = rows[manager(i)]?.name ?? null;
    const text = responsibilities(state, i);
    if (text || !previous || 'instructions' in previous) member.instructions = text;
    members[row.name] = member;
  }
  const order = (seats.length ? seats : indices()).map((i) => rows[i].name);
  const original = editingName && directory.teams[editingName];
  const profile = { members };
  if (
    !original ||
    original.includeRoster ||
    rows.some((row) => !row.existing) ||
    Object.keys(original.members).length !== rows.length
  )
    profile.includeRoster = true;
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
  next.teams = { ...next.teams, [name]: profile };
  return { name, directory: next, revision, receipt };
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
  const rows = names.map((name) => {
    const m = original.members[name],
      agent = directory.agents[name];
    return {
      ...blank(name, agent.ai, m.jobTitle),
      existing: true,
      status: agent.status || 'active',
      model: agent.model || '',
      effort: agent.effort || '',
      manager: m.reportsTo == null ? HUMAN_MANAGER : names.indexOf(m.reportsTo),
      instructions: m.instructions ?? '',
      position: original.positions?.[name],
      id: original.paneIds?.[name] ?? 'member-' + (order.indexOf(name) + 1),
    };
  });
  Object.assign(state, {
    rows,
    team,
    editingName: team,
    imported,
    seats,
    agreement,
    template,
    leader: CUSTOM,
    manual: true,
    page: PAGE.MEMBERS,
  });
  const { children } = hierarchy(state);
  const roots = children(HUMAN_MANAGER);
  if (roots.length === rows.length) state.leader = FLAT;
  else if (roots.length === 1 && children(roots[0]).length === rows.length - 1) state.leader = roots[0];
  rows.forEach((r, j) => {
    const text = r.instructions;
    delete r.instructions;
    if (text !== responsibilities(state, j)) r.instructions = text;
  });
}

export function draftData({
  revision,
  rows,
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
  return { revision, rows, team, leader, seats, agreement, template, editingName, manual, imported, receipt };
}

export function resumeDraft(state) {
  const { revision, draft, directory } = state;
  if (draft.editingName && revision !== draft.revision)
    throw new Error('This team changed since the draft. Open the saved team to review it.');
  const values = draftData(draft);
  delete values.revision;
  Object.assign(state, values, { page: PAGE.MEMBERS, resumed: true });
  for (const row of state.rows.filter((r) => r.existing)) {
    const agent = directory.agents[row.name];
    if (!state.editingName || !agent || agent.status === 'retired') row.existing = false;
  }
}
