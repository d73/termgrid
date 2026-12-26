import {summary} from './team-choices.js';
import { button, esc, icon, option } from './team-ui.js';
import { hierarchy, CUSTOM, FLAT, HUMAN_MANAGER } from './team-model.js';
import { resetSeats } from './team-layout.js';
// Keep zoom local to the wizard. Rebuilding the hierarchy should not reset it.
export function reportingZoom() {
  let percent = 100;
  return (dialog) => {
    const chart = dialog.querySelector('.tree, .chart, .guide .org');
    if (!chart) return;
    const viewport = document.createElement('div');
    viewport.className = 'reporting-viewport';
    const reset = document.createElement('button');
    reset.type = 'button';
    reset.className = 'reporting-zoom quiet';
    reset.title = 'Scroll over the chart to zoom. Click to reset.';
    reset.setAttribute('aria-label', 'Reset reporting zoom');
    chart.before(reset, viewport);
    viewport.append(chart);
    function apply(next, x = 0, y = 0) {
      const ratio = next / percent;
      const left = (viewport.scrollLeft + x) * ratio - x;
      const top = (viewport.scrollTop + y) * ratio - y;
      percent = next;
      chart.style.zoom = percent / 100;
      reset.textContent = percent + '%';
      viewport.scrollLeft = left;
      viewport.scrollTop = top;
    }
    apply(percent);
    reset.onclick = () => apply(100);
    viewport.addEventListener('wheel', event => {
      if (!event.deltaY || event.shiftKey || event.ctrlKey || event.metaKey) return;
      event.preventDefault();
      const bounds = viewport.getBoundingClientRect();
      const next = Math.max(40, Math.min(200, percent - Math.sign(event.deltaY) * 10));
      apply(next, event.clientX - bounds.left, event.clientY - bounds.top);
    }, { passive: false });
  };
}

export function reporting(state) {
  const { rows, leader, chartHistory } = state;

  const { nodes, node: entry, manager, children, branch } = hierarchy(state);
  const card = (i) => {
    const row = entry(i);
    const group = i < 0;
    const direct = children(i);
    const excluded = new Set(branch(i));
    const count = direct.filter((j) => j >= 0).length;
    const controls = group
      ? button('renameGroup', 'Rename', '', `data-index="${i}"`) + button('ungroup', 'Ungroup', '', `data-index="${i}"`)
      : '';
    return `<div class="node ${group ? 'group-header' : ''}" ${group ? 'tabindex="0"' : ''} draggable="true" data-inspect-kind="${group ? 'Group' : 'Member'}" data-inspect-id="${esc(row.name)}" data-drop="${i}">⠿
        ${group ? '' : `<input type="checkbox" data-group-member value="${i}" aria-label="Select ${esc(row.name)}">` + icon(row.ai)}
        <div class="grow"><b>${esc(row.name)}</b><small>${group ? 'Group · ' + count + ' direct member' + (count === 1 ? '' : 's') : esc(row.title+' · '+summary(state.detected,row))}</small></div>
        <label>Reports to <select data-field="parent" data-index="${i}" aria-label="Manager of ${esc(row.name)}">
        ${option(HUMAN_MANAGER, 'You', manager(i))}${nodes()
          .filter((j) => !excluded.has(j))
          .map((j) => option(j, (j < 0 ? 'Group · ' : '') + entry(j).name, manager(i)))
          .join('')}
        </select></label>${controls}</div>`;
  };
  const tree = (i) => {
    const direct = children(i);
    const members = i < 0 ? direct.filter((j) => j >= 0) : [];
    // A group box contains only its own agents. Their reports stay outside the border.
    const body = i < 0
      ? `<div class="group-box">${card(i)}${members.map(card).join('')}</div>`
      : card(i);
    const reports = i < 0 ? [...direct.filter((j) => j < 0), ...members.flatMap(children)] : direct;
    return `<li>${body}${reports.length ? `<ul>${reports.map(tree).join('')}</ul>` : ''}</li>`;
  };
  const node = (r) =>
    `<div class="node">${icon(r.ai)}<div><b>${esc(r.name)}</b><small>${esc(r.title+' · '+summary(state.detected,r))}</small></div></div>`;
  return `<div class="row"><div><h2>Who reports to whom?</h2><p>${leader === CUSTOM ? 'Drag onto a manager to report to them. Drag far sideways to clear reporting links.' : 'Choose Custom to organize multiple groups or reporting levels.'}</p></div>
      <select data-field="leader" aria-label="Reporting structure">${option(FLAT, 'Flat team', leader)}
      ${rows.map((r, i) => option(i, 'Single leader · ' + r.name, leader)).join('')}${option(CUSTOM, 'Custom', leader)}</select></div>
      ${
        leader === CUSTOM
          ? `<div class="tree"><div class="row"><span class="you" data-drop="${HUMAN_MANAGER}">You</span>
      <small>Drag selected agents or press G to group. Select a group header and press Delete or Backspace to ungroup.</small></div><ul>${children(HUMAN_MANAGER).map(tree).join('')}</ul></div>`
          : `
      <div class="chart"><div class="you">You</div><div class="stem"></div>
      ${leader === FLAT ? '' : node(rows[leader]) + (rows.length > 1 ? '<div class="stem"></div>' : '')}
      <div class="leaf">${rows
        .filter((_, i) => i !== leader)
        .map((r) => `<div><div class="stem"></div>${node(r)}</div>`)
        .join('')}</div></div>
      `
      }
      <div class="tools">${leader === CUSTOM ? button('createGroup', 'Group selected (0)', 'primary', 'disabled') : ''}<p class="grow">Reporting guides instructions. Permissions stay the same.</p>
      ${button('undoChart', 'Undo', '', chartHistory.length ? '' : 'disabled')}${button('flat', 'Reset to flat')}</div>`;
}

export function changeManager(state, next, i, parent) {
  const { rows, leader } = state;
  const { indices, manager, branch, node } = hierarchy(state);
  const parents = indices().map(manager);
  if (i !== undefined && branch(i).includes(parent))
    throw new Error('A manager cannot report to a member of their own group.');
  if (leader === CUSTOM && next !== CUSTOM) {
    const message =
      next === FLAT
        ? 'Everyone will report to you. Continue?'
        : 'Everyone except ' + rows[next].name + ' will report to ' + rows[next].name + '. Continue?';
    const warning = state.groups.length ? 'This removes all groups. ' : '';
    if (!confirm(warning + message)) return;
  }
  rememberChart(state);
  rows.forEach((r, j) => (r.manager = parents[j]));
  if (i !== undefined) node(i).manager = parent;
  if (next !== CUSTOM) state.groups = [];
  state.leader = next;
  chartChanged(state);
}

function rememberChart(state) {
  const { indices, manager } = hierarchy(state);
  state.chartHistory.push({ leader: state.leader, parents: indices().map(manager), groups: structuredClone(state.groups) });
}

export function detachReports(state, id) {
  const { node, children } = hierarchy(state);
  const reports = children(id).filter((j) => id >= 0 || j < 0);
  rememberChart(state);
  node(id).manager = HUMAN_MANAGER;
  for (const j of reports) node(j).manager = HUMAN_MANAGER;
  chartChanged(state);
}

export function editGroup(state, action, id, selected, name, target) {
  const { groups } = state;
  const { node, nodes, children, manager, branch } = hierarchy(state);
  if (action !== 'ungroup') {
    const key = (value) => value.normalize('NFKC').toLowerCase();
    if (!name || name.length > 80 || key(name) === 'you' ||
        nodes().some((j) => j !== id && key(node(j).name) === key(name)))
      throw new Error('Choose a unique group name of 1 to 80 characters.');
  }
  if (action === 'createGroup') {
    if (selected.length < 2 || groups.length >= 32)
      throw new Error('Select at least two agents. A team can have up to 32 groups.');
    const parents = new Set(selected.map(manager));
    const parent = target ?? (parents.size === 1 ? manager(selected[0]) : HUMAN_MANAGER);
    if (selected.some((j) => branch(j).includes(parent)))
      throw new Error('A group cannot report to one of its own members or their reports.');
    const newId = Math.min(CUSTOM, ...groups.map((g) => g.id)) - 1;
    rememberChart(state);
    groups.push({ id: newId, name, manager: parent });
    for (const j of selected) node(j).manager = newId;
  } else {
    rememberChart(state);
    if (action === 'renameGroup') node(id).name = name;
    else {
      for (const j of children(id)) node(j).manager = manager(id);
      state.groups = groups.filter((g) => g.id !== id);
    }
  }
  chartChanged(state);
}

function chartChanged(state) {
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
  state.groups = previous.groups;
  state.rows.forEach((r, j) => (r.manager = previous.parents[j]));
  if (!state.manual) resetSeats(state);
  state.dirty = true;
}
