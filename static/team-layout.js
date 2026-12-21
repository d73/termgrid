import {summary} from './team-choices.js';
import { autoRetile, intersects } from './grid.js';
import { button, esc, icon } from './team-ui.js';
import { hierarchy, HUMAN_MANAGER } from './team-model.js';

export function layout({ rows, preview, swap, history, imported, detected }) {
  const spaces = [...new Set(preview.map((p) => p.workspace))];
  const selected = preview[swap];
  return `<div class="row"><div><h2>Arrange terminals</h2><p>Drag or select two panes to swap. Select one to move or resize it.</p></div>
      <div class="tools">${button('undo', 'Undo', '', history.length ? '' : 'disabled')}${imported ? '' : button('reset', 'Reset layout')}</div></div>
      ${
        imported
          ? `<div class="hint">${imported.shells.map((s) => esc(s.position.workspace + ' · ' + s.name + ' (' + s.template + ')')).join(' &nbsp; / &nbsp; ')}</div>`
          : `<div class="tools hint">${button('balanced', 'Balanced')}${button('hierarchy', 'Hierarchy')}${button('groups', 'Group workspaces')}</div>`
      }
      ${
        selected
          ? `<div class="tools placement"><b>${esc(selected.name)}</b>
        <label>Workspace<input data-place="workspace" value="${esc(selected.workspace)}" maxlength="80"></label>
        ${['x', 'y', 'w', 'h'].map((k, i) => `<label>${['X', 'Y', 'Width', 'Height'][i]}<input type="number" data-place="${k}" value="${selected.rect[k]}"></label>`).join('')}
        ${button('place', 'Apply', 'primary')}</div>`
          : ''
      }
      ${spaces
        .map(
          (space) => `<div class="hint"><b>${esc(space)}</b></div>
      <div class="seats">${preview
        .map((p, i) => {
          if (p.workspace !== space) return '';
          const r = rows.find((row) => row.name === p.name);
          return `<button draggable="true" data-drop="${i}" class="seat ${p.onLeave ? 'absent' : ''}" data-do="swap" data-index="${i}" aria-pressed="${swap === i}">
        <span class="row"><span class="person">${icon(r.ai)}<b>${esc(p.name)}</b><small>${esc(r.title)}</small></span>⠿</span>
        ${p.onLeave ? '<code>On leave · Seat reserved</code>' : `<code><strong>❯</strong> ${esc(summary(detected,r))} &nbsp;▏</code>`}</button>`;
        })
        .join('')}</div>`,
        )
        .join('')}`;
}

export function resetSeats(state) {
  state.seats = hierarchy(state).ordered();
  state.swap = null;
  state.manual = false;
  state.rows.forEach((row) => delete row.position);
}

export function fillSeat(rows, row) {
  const spaces = new Set(rows.map((r) => r.position?.workspace).filter(Boolean));
  for (const workspace of spaces) {
    for (let y = 0; y <= 9; y++)
      for (let x = 0; x <= 9; x++) {
        const rect = { workspace, x, y, w: 3, h: 3 };
        if (!rows.some((r) => r.position?.workspace === workspace && intersects(rect, r.position))) {
          row.position = rect;
          return;
        }
      }
  }
  let n = 1;
  while (spaces.has('AI ' + n)) n++;
  row.position = { workspace: 'AI ' + n, x: 0, y: 0, w: 12, h: 12 };
}

function rememberPositions({ rows, preview }) {
  for (const p of preview) rows.find((r) => r.name === p.name).position = { workspace: p.workspace, ...p.rect };
  for (const row of rows) if (!row.position) fillSeat(rows, row);
}
function tile(rows, group, workspace) {
  const rects = autoRetile(Object.fromEntries(group.map((i, y) => [i, { x: 0, y }])));
  for (const i of group) rows[i].position = { workspace, ...rects[i] };
}
function restore(state, prior) {
  state.seats = prior.seats;
  state.manual = prior.manual;
  state.rows.forEach((row, index) => (row.position = prior.positions[index]));
}
function swapSeats(state, index, position) {
  const { rows, preview, swap, seats } = state;
  rememberPositions(state);
  const a = rows.findIndex((r) => r.name === preview[swap].name);
  if (position) rows[a].position = position;
  else {
    const b = rows.findIndex((r) => r.name === preview[index].name);
    [rows[a].position, rows[b].position] = [rows[b].position, rows[a].position];
    const first = seats.indexOf(a),
      second = seats.indexOf(b);
    [seats[first], seats[second]] = [b, a];
  }
  state.manual = true;
}

export async function arrange(state, action, i, position, refreshPreview) {
  const { rows, manual, seats, history, swap } = state;
  const { indices, ordered, children, branch } = hierarchy(state);
  if (action === 'swap' && (swap === null || swap === i)) {
    state.swap = swap === null ? i : null;
    return;
  }
  const before = { manual, seats: [...seats], positions: rows.map((r) => r.position) };
  try {
    switch (action) {
      case 'undo':
        restore(state, history.at(-1));
        break;
      case 'reset':
      case 'hierarchy':
        resetSeats(state);
        break;
      case 'balanced':
        state.seats = indices();
        tile(rows, state.seats, 'AI');
        state.manual = true;
        break;
      case 'groups':
        state.seats = ordered();
        children(HUMAN_MANAGER).forEach((root, k) => tile(rows, branch(root).filter((i) => i >= 0), 'Group ' + (k + 1)));
        state.manual = true;
        break;
      default:
        swapSeats(state, i, position);
    }
    await refreshPreview();
    if (action === 'undo') history.pop();
    else history.push(before);
    state.swap = null;
    state.dirty = true;
  } catch (error) {
    restore(state, before);
    throw error;
  }
}
