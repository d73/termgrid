import { showAgents } from './team-retirement.js';
import { pickLayout } from './team-import.js';
import { button, esc } from './team-ui.js';
import {
  initialState,
  candidate,
  openSavedTeam,
  draftData,
  resumeDraft,
  draftKey,
  clearHistory,
  FLAT,
  PAGE,
  AGREEMENT_TAB,
} from './team-model.js';
import { roster, duplicate, removeMember, useTrio } from './team-roster.js';
import { reporting, changeManager, undoChart } from './team-reporting.js';
import { instructions, draftSection } from './team-instructions.js';
import { layout, arrange, resetSeats } from './team-layout.js';
import { list, finish, launchAction } from './team-launch.js';
import { bindEvents, readPosition, addRow } from './team-events.js';

const steps = ['Members', 'Reporting', 'Instructions', 'Layout'];
const screens = [roster, reporting, instructions, layout, finish];

async function saveTeam(state, post) {
  const { team, editingName, resumed } = state;
  const payload = candidate(state);
  if (editingName) {
    const summary = await post('/edit', payload);
    if (
      summary.affectedTeams.length &&
      !confirm(
        [
          'Save changes to ' + team + '?',
          ...Object.entries(summary.availability || {}).map(
            ([member, status]) => member + (status === 'active' ? ' will return to work.' : ' will go on leave.'),
          ),
          ...summary.files,
          summary.restart ? 'Restart the active team to apply changes.' : '',
        ].join('\n'),
      )
    )
      return false;
    payload.confirm = summary;
  }
  const result = await post(editingName ? '/edit' : '/create', payload);
  state.path = result.path;
  state.dirty = false;
  if (resumed)
    try {
      localStorage.removeItem(draftKey);
    } catch {
      /* storage is optional */
    }
  return true;
}

async function importTeam(state, { dialog, request }) {
  if (state.dirty && !confirm('Replace your unsaved roster with an imported copy?')) return;
  const picked = await pickLayout(dialog, request, state.directory, esc);
  if (!picked) return;
  const { team, rows, imported, receipt } = picked;
  Object.assign(state, {
    team,
    rows,
    imported,
    receipt,
    seats: [...rows.keys()],
    page: PAGE.MEMBERS,
    leader: FLAT,
    tab: AGREEMENT_TAB,
    manual: true,
    dirty: true,
  });
  clearHistory(state);
}

export async function openTeams(transport, build) {
  if (document.querySelector('.team-wizard')) return;
  const request = (method, body) =>
    transport.request('/api/teams' + method, body ? { method: 'POST', body: JSON.stringify(body) } : {});
  const [snapshot, detected] = await Promise.all([request(''), request('/providers')]);
  if (document.querySelector('.team-wizard')) return;
  const dialog = document.createElement('dialog');
  dialog.className = 'team-wizard';
  dialog.setAttribute('aria-labelledby', 'team-heading');
  const find = (selector) => dialog.querySelector(selector);
  const post = async (route, body) => {
    dialog.inert = true;
    try {
      return await request(route, body);
    } finally {
      dialog.inert = false;
    }
  };
  let draft;
  try {
    draft = JSON.parse(localStorage.getItem(draftKey));
  } catch {
    /* storage may be disabled */
  }
  const state = initialState(snapshot, detected, draft, build);
  const ui = { dialog, transport, request, post, find, render, problem, reopen };

  function reopen() {
    dialog.close();
    dialog.remove();
    return openTeams(transport, false);
  }
  function problem(message) {
    const error = find('[role=alert]');
    error.textContent = message;
    error.focus();
  }
  function render() {
    const { page, editingName, activeTeam, preview, rows, tab } = state;
    const editing = page >= PAGE.MEMBERS && page <= PAGE.LAYOUT;
    dialog.innerHTML = `<div class="wrap"><div class="row"><h1 id="team-heading">${page === PAGE.SAVED ? 'Teams' : editingName ? 'Edit ' + esc(editingName) : 'Build a team'}</h1>
      ${activeTeam ? `<span class="tag">${esc(activeTeam)} active</span>` : '<small>No active team</small>'}</div>
      ${page === PAGE.SAVED ? '' : `<nav aria-label="Team setup">${steps.map((s, i) => `<button data-do="step" data-index="${i}" class="${i === page ? 'selected' : i < page ? 'done' : ''}" ${i === page || (!editingName && i > page) || !editing ? 'disabled' : ''}><i>${i < page ? '✓' : i + 1}</i>${s}</button>`).join('<hr>')}</nav>`}
      <main><article>${page === PAGE.SAVED ? list(state) : screens[page](state)}<div role="alert" tabindex="-1"></div></article>
      <footer>${button('cancel', editing ? 'Cancel' : 'Done', 'quiet')}<div class="grow"></div>
      ${editing ? button('draft', 'Save draft', 'quiet') + (page !== PAGE.MEMBERS ? button('back', 'Back') : '') + button('next', ['Next →', 'Next →', 'Approve & continue →', 'Save team'][page], 'primary') : ''}</footer></main></div>`;
    dialog.querySelectorAll('.seat').forEach((el) => {
      const { x, y, w, h } = preview[el.dataset.index].rect;
      el.style.gridArea = `${y + 1} / ${x + 1} / span ${h} / span ${w}`;
    });
    const details = find('details');
    if (details)
      details.ontoggle = async () => {
        if (!details.open) return;
        try {
          const result = await request('/preview', candidate(state));
          details.querySelector('pre').textContent = result.members.find((p) => p.name === rows[tab].name).text;
        } catch (error) {
          problem(error.message);
        }
      };
  }
  function close() {
    if (!state.dirty || confirm('Discard unsaved team changes?')) dialog.close();
  }
  dialog.addEventListener('cancel', (e) => {
    e.preventDefault();
    if (!dialog.inert) close();
  });
  dialog.addEventListener('close', () => dialog.remove());
  bindEvents(state, ui);
  async function refreshPreview() {
    state.preview = (await post('/preview', candidate(state))).members;
  }

  async function navigate(next) {
    if (next > state.page) {
      if (!state.seats.length) resetSeats(state);
      await refreshPreview();
    }
    Object.assign(state, { page: next, tab: AGREEMENT_TAB, swap: null });
  }

  async function dispatch(control) {
    const action = control.dataset.do,
      i = Number(control.dataset.index);
    const rowIndex = () => Number(control.closest('tr').dataset.row);
    let notice;
    switch (action) {
      case 'cancel':
        return close();
      case 'agents':
        if (await showAgents(dialog, request, state, state.owners, esc)) await reopen();
        return;
      case 'new':
        state.page = PAGE.MEMBERS;
        break;
      case 'import':
        await importTeam(state, ui);
        break;
      case 'edit':
        openSavedTeam(state, state.saved[i]);
        break;
      case 'resume':
        resumeDraft(state);
        if (draft.revision !== state.revision)
          notice = 'The directory changed since this draft. Review the roster before continuing.';
        break;
      case 'draft':
        if (draft && !state.resumed && !confirm('Replace the previously saved draft?')) return;
        localStorage.setItem(draftKey, JSON.stringify(draftData(state)));
        state.dirty = false;
        dialog.close();
        return;
      case 'refresh':
        Object.assign(detected, await request('/providers'));
        break;
      case 'copy':
        return addRow(state, ui, duplicate(state.rows[rowIndex()]));
      case 'add':
        return addRow(state, ui);
      case 'trio':
        notice = useTrio(state);
        break;
      case 'remove':
        removeMember(state, rowIndex());
        break;
      case 'flat':
        changeManager(state, FLAT);
        break;
      case 'undoChart':
        undoChart(state);
        break;
      case 'write':
        return draftSection(state, ui);
      case 'member':
        state.tab = i;
        break;
      case 'step':
        await navigate(i);
        break;
      case 'back':
        await navigate(state.page - 1);
        break;
      case 'reset':
      case 'undo':
      case 'place':
      case 'swap':
      case 'balanced':
      case 'hierarchy':
      case 'groups':
        await arrange(state, action, i, action === 'place' ? readPosition(dialog) : null, refreshPreview);
        break;
      case 'next':
        if (state.page < PAGE.LAYOUT) await navigate(state.page + 1);
        else if (await saveTeam(state, post)) state.page = PAGE.COMPLETE;
        break;
      case 'launch':
      case 'stop':
      case 'manage':
      case 'projects':
        return launchAction(state, ui, action, i);
      default:
        return;
    }
    render();
    if (notice) problem(notice);
    if (action === 'swap') dialog.querySelectorAll('.seat')[i]?.focus();
  }

  dialog.addEventListener('click', async (e) => {
    const control = e.target.closest('[data-do]');
    if (!control || dialog.inert) return;
    try {
      await dispatch(control);
    } catch (error) {
      problem(error.message);
    }
  });
  document.body.append(dialog);
  render();
  dialog.showModal();
}
