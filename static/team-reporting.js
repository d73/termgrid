import { button, esc, icon, option } from './team-ui.js';
import { hierarchy, CUSTOM, FLAT, HUMAN_MANAGER } from './team-model.js';
import { resetSeats } from './team-layout.js';
export function reporting(state) {
  const { rows, leader, chartHistory } = state;
  const { indices, manager, children, branch } = hierarchy(state);
  const tree = (i) => {
    const row = rows[i];
    return `<li><div class="node" draggable="true" data-drop="${i}">⠿ ${icon(row.ai)}
        <div class="grow"><b>${esc(row.name)}</b><small>${esc(row.title)}</small></div>
        <label>Reports to <select data-field="parent" data-index="${i}" aria-label="Manager of ${esc(row.name)}">
        ${option(HUMAN_MANAGER, 'You', manager(i))}${indices()
          .filter((j) => !branch(i).includes(j))
          .map((j) => option(j, rows[j].name, manager(i)))
          .join('')}
        </select></label></div>${children(i).length ? `<ul>${children(i).map(tree).join('')}</ul>` : ''}</li>`;
  };
  const node = (r) =>
    `<div class="node">${icon(r.ai)}<div><b>${esc(r.name)}</b><small>${esc(r.title)}</small></div></div>`;
  return `<div class="row"><div><h2>Who reports to whom?</h2><p>Choose Custom to organize multiple groups or reporting levels.</p></div>
      <select data-field="leader" aria-label="Reporting structure">${option(FLAT, 'Flat team', leader)}
      ${rows.map((r, i) => option(i, 'Single leader · ' + r.name, leader)).join('')}${option(CUSTOM, 'Custom', leader)}</select></div>
      ${
        leader === CUSTOM
          ? `<div class="tree"><div class="row"><span class="you" data-drop="${HUMAN_MANAGER}">You</span>
      <small>Drag a member onto a manager or choose Reports to.</small></div><ul>${children(HUMAN_MANAGER).map(tree).join('')}</ul></div>`
          : `
      <div class="chart"><div class="you">You</div><div class="stem"></div>
      ${leader === FLAT ? '' : node(rows[leader]) + (rows.length > 1 ? '<div class="stem"></div>' : '')}
      <div class="leaf">${rows
        .filter((_, i) => i !== leader)
        .map((r) => `<div><div class="stem"></div>${node(r)}</div>`)
        .join('')}</div></div>
      `
      }
      <div class="tools"><p class="grow">Reporting guides instructions. Permissions stay the same.</p>
      ${button('undoChart', 'Undo', '', chartHistory.length ? '' : 'disabled')}${button('flat', 'Reset to flat')}</div>`;
}

export function changeManager(state, next, i, parent) {
  const { rows, leader, chartHistory } = state;
  const { indices, manager, branch } = hierarchy(state);
  const parents = indices().map(manager);
  if (i !== undefined && branch(i).includes(parent))
    throw new Error('A manager cannot report to a member of their own group.');
  if (leader === CUSTOM && next !== CUSTOM) {
    const message =
      next === FLAT
        ? 'Everyone will report to you. Continue?'
        : 'Everyone except ' + rows[next].name + ' will report to ' + rows[next].name + '. Continue?';
    if (!confirm(message)) return;
  }
  chartHistory.push({ leader, parents });
  rows.forEach((r, j) => (r.manager = j === i ? parent : parents[j]));
  state.leader = next;
  if (!state.manual) {
    resetSeats(state);
    state.history.length = 0;
  }
  state.dirty = true;
}

export function undoChart(state) {
  const previous = state.chartHistory.pop();
  if (!previous) return;
  state.leader = previous.leader;
  state.rows.forEach((r, j) => (r.manager = previous.parents[j]));
  if (!state.manual) resetSeats(state);
  state.dirty = true;
}
