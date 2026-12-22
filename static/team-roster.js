import {available,aiName,selectors,newSettings,validModel} from './team-choices.js';
import { button, esc, icon, option, providers } from './team-ui.js';
import { validJobTitle, assigned, blank, clearHistory, hierarchy, FLAT, HUMAN_MANAGER, AGREEMENT_TAB } from './team-model.js';
import { fillSeat } from './team-layout.js';

export function titleOptions({ directory, rows, jobTitles = [] }) {
  const saved = Object.values(directory.teams).flatMap(t => Object.values(t.members).map(m => m.jobTitle));
  const titles = [...jobTitles, ...saved, ...rows.map(row => row.title.trim())].filter(validJobTitle);
  return [...new Set(titles)].sort().map(title => `<option value="${esc(title)}"></option>`).join('');
}

function fieldFor(index) {
  return (key, text) => `data-field="${key}" aria-label="${text} ${index + 1}"`;
}

export function updateProvider(state, tr) {
  const index = Number(tr.dataset.row);
  const row = state.rows[index];
  const fields = selectors(state, row, fieldFor(index));
  tr.querySelector('[data-field="ai"]').value = row.ai;
  tr.querySelector('.avatar').outerHTML = icon(row.ai);
  for (const key of ['model', 'effort']) {
    tr.querySelector(`[data-field="${key}"]`).outerHTML = fields[key];
  }
}

export function roster(state) {
  const {jobTitles, editingName, team, activeTeam, rows, imported, directory, detected} = state;
  const ais = available(state);
  return `<div class="row"><div><h2>Who’s on the team?</h2><p>Choose a unique name for each agent. Each agent belongs to one team.</p></div>
      <label>Team name<input data-field="team" ${editingName ? 'disabled' : ''} value="${esc(team)}" placeholder="Team name" maxlength="80"></label></div>
      ${editingName ? `<p class="hint">${(state.activeTeams || [activeTeam]).includes(editingName) ? 'Stop this team before changing availability.' : 'Members on leave keep their seats and stay offline. Returning makes them eligible at the next launch.'}</p>` : ''}
      <div class="scroll"><table class="${editingName ? 'edit-roster' : ''}"><thead><tr><th>Name</th><th>AI</th><th>Model</th><th>Effort</th><th>Job title</th>${editingName ? '<th>Availability</th>' : ''}<th></th></tr></thead><tbody>
      ${rows
        .map((r, i) => {
          const field = fieldFor(i);
          const fields = selectors(state, r, field, ais);
          return `<tr data-row="${i}"><td><input ${field('name', 'Name')} ${r.existing ? 'disabled' : ''} value="${esc(r.name)}" maxlength="80" placeholder="Name">
          </td>
          <td><div class="person">${icon(r.ai)}${fields.ai}</div></td>
          <td>${fields.model}</td>
          <td>${fields.effort}</td>
          <td><input ${field('title', 'Job title')} value="${esc(r.title)}" placeholder="Job title" list="team-titles"></td>
          ${
            editingName
              ? `<td>${
                  r.existing
                    ? `<select class="availability" data-field="status" aria-label="Availability of ${esc(r.name)}" ${(state.activeTeams || [activeTeam]).includes(editingName) ? 'disabled' : ''}>
            ${option('active', 'Active', r.status)}${option('on_leave', 'On leave', r.status)}</select>`
                    : 'Active'
                }</td>`
              : ''
          }
          <td>${imported ? '' : button('copy', '⧉', 'quiet', `title="Duplicate settings" aria-label="Duplicate member ${i + 1}"`) + button('remove', '×', 'quiet', `aria-label="Remove member ${i + 1}"`)}</td></tr>`;
        })
        .join('')}</tbody></table></div>
      <datalist id="team-titles">${titleOptions({ directory, rows, jobTitles })}</datalist>
      ${
        imported && rows.length
          ? ''
          : `
      <div class="tools">${button('add', '＋ Add agent')}
        ${editingName ? '' : button('trio', 'Use Trio preset', 'quiet') + button('import', 'Import layout')}<div class="grow"></div><small>${rows.length} member${rows.length === 1 ? '' : 's'}</small></div>
      <small>Paste multiple names or tab-separated rows into an empty Name field. Use the column order above.</small>`
      }
      ${editingName ? '' : `<div class="hint">${ais.map(ai=>esc(aiName(ai))+' '+(detected[ai]?'detected':'via ACP')).join(' · ') || 'No available AIs.'}
      ${button('refresh', 'Refresh', 'quiet')}${Object.values(directory.agents).some((a) => a.originalName) ? '<p>Reused names get fresh local folders. Check aiChat history and permissions separately.</p>' : ''}<p>Use a single role name such as Reviewer or Team_Lead. Model and effort follow CLI defaults until edited. Choose Default to follow the CLI again.</p></div>`}`;
}

export function append(state, row) {
  const { rows, imported, seats, manual } = state;
  if (rows.length === 1 && !rows[0].name && !rows[0].title) {
    rows.length = 0;
    seats.length = 0;
  }
  if (imported && !rows.length) {
    const workspace = imported.workspaces.find(
      (s) => !imported.shells.some((p) => p.position.workspace === s.workspace),
    );
    if (workspace) row.position = { workspace: workspace.workspace, x: 0, y: 0, w: 12, h: 12 };
    else fillSeat(rows, row);
  } else if (rows.some((r) => r.position)) fillSeat(rows, row);
  rows.push(row);
  clearHistory(state);
  if (imported) state.seats = hierarchy(state).indices();
  else if (manual && seats.length) seats.push(rows.length - 1);
  else state.seats = [];
  state.dirty = true;
}

export function duplicate({ ai, title, model, effort }) {
  return { ...blank('', ai, title), model, effort };
}

export function pasteRows(state, index, text) {
  const { rows, efforts } = state;
  if (rows[index].name || rows[index].title || rows[index].model || rows[index].effort)
    throw new Error('Add a blank row before pasting multiple members.');
  const lines = text.split('\n');
  if (rows.length - 1 + lines.length > 32) throw new Error('A team can have up to 32 members.');
  const incoming = [];
  for (const line of lines) {
    const [name, provider, model = '', effort = '', title = '', ...extra] = line.split('\t');
    const ai = provider?.toLowerCase() || rows[index].ai;
    if (
      !name ||
      name !== name.trim() ||
      extra.length ||
      !Object.hasOwn(providers, ai) ||
      (state.detected.catalog && (!available(state).includes(ai) || !validModel(state.detected,{ai,model}))) ||
      (effort && !efforts[ai].includes(effort))
    )
      throw new Error(
        `Check pasted row ${incoming.length + 1}. Use Name, AI, Model, Effort and Job title, separated by tabs.`,
      );
    incoming.push({ ...blank(name, ai, title), model, effort });
  }
  const titles = incoming.map(row => row.title);
  Object.assign(rows[index], incoming.shift());
  for (const row of incoming) append(state, row);
  state.dirty = true;
  return titles;
}

export function editMember(row, key, value, state) {
  if (key === 'ai' && row.ai !== value) {
    if ((row.model || row.effort) && !confirm('Use the new AI’s model and effort defaults?')) return;
    Object.assign(row,newSettings(state,value));
  }
  row[key] = value;
}

export function useTrio(state) {
  const { rows, owners } = state;
  if (rows.some((r) => r.name || r.title) && !confirm('Replace the current roster with Trio?')) return;
  const preset = [
    blank('Claude', 'claude', 'Reviewer'),
    blank('Agy', 'agy', 'Artist'),
    blank('Codex', 'codex', 'Architect'),
  ];
  if (state.detected.catalog && preset.some(row=>!available(state).includes(row.ai)))
    throw Error('The Trio preset requires all three AIs.');
  state.rows = preset.map(row=>({...row,...newSettings(state,row.ai)}));
  Object.assign(state, { team: state.team || 'Trio', leader: FLAT, groups: [], seats: [], dirty: true, manual: false });
  clearHistory(state);
  const taken = state.rows.find((r) => owners.has(r.name));
  if (taken) return assigned(taken.name, owners.get(taken.name));
}

export function removeMember(state, removed) {
  const { rows, seats, leader, manual } = state;
  const { children } = hierarchy(state);
  const directs = children(removed);
  const notice = [
    rows[removed].existing
      ? 'Removing ' + rows[removed].name + ' keeps the name reserved. This agent cannot join another team.'
      : '',
    directs.length ? 'Direct reports will move under You.' : '',
  ].filter(Boolean);
  if (notice.length && !confirm([...notice, 'Remove member?'].join('\n'))) return;
  rows.splice(removed, 1);
  const reindex = (j) => (j === removed ? HUMAN_MANAGER : j > removed ? j - 1 : j);
  [...rows, ...state.groups].forEach((r) => (r.manager = reindex(r.manager ?? HUMAN_MANAGER)));
  state.seats = seats.filter((j) => j !== removed).map(reindex);
  clearHistory(state);
  if (leader === removed) state.leader = FLAT;
  else if (leader > removed) state.leader--;
  if (!rows.length) rows.push({...blank(),...newSettings(state)});
  if (!manual) state.seats = [];
  state.tab = AGREEMENT_TAB;
  state.dirty = true;
}
