import { beginSetup, setupController } from './team-setup.js';
import { showAgents } from './team-retirement.js';
import { pickLayout } from './team-import.js';
import { button, esc, iconButton } from './team-ui.js';
import { candidate, FLAT, PAGE } from './team-model.js';
import { TeamWizard } from './team-wizard.js';
import { roster, duplicate, removeMember, useTrio } from './team-roster.js';
import { reporting, reportingZoom, changeManager, undoChart, editGroup } from './team-reporting.js';
import { instructions, draftSection } from './team-instructions.js';
import { layout, arrange } from './team-layout.js';
import { list, finish, launchAction } from './team-launch.js';
import { bindEvents, readPosition, addRow, createGroup } from './team-events.js';

const steps = ['Members', 'Reporting', 'Instructions', 'Layout'];
const screens = [roster, reporting, instructions, layout, finish];

function approveEdit(team, summary) {
  return confirm(
    [
      'Save changes to ' + team + '?',
      ...Object.entries(summary.renames || {}).map(([from, to]) => `Rename ${from} → ${to}`),
      ...(summary.renames ? ['Existing workspace files and chat history stay under the old names.'] : []),
      ...Object.entries(summary.availability || {}).map(
        ([member, status]) => member + (status === 'active' ? ' will return to work.' : ' will go on leave.'),
      ),
      ...summary.files,
      summary.restart ? 'Restart the active team to apply changes.' : '',
    ].join('\n'),
  );
}

let currentWizard;

export function checkpointTeam() {
  if (!currentWizard?.state.dirty) return false;
  try {
    return currentWizard.checkpoint(window.sessionStorage);
  } catch {
    if (!confirm('This window could not save your draft. Discard changes and reload?')) return null;
    return false;
  }
}

export async function openTeams(transport, build, panel = null) {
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
  const wizard = new TeamWizard(snapshot, detected, build, post);
  const { state } = wizard;
  state.standalone = Boolean(document.querySelector('.builder-home'));
  const ui = { dialog, transport, request, post, find, render, problem, reopen };

  const mountZoom = reportingZoom();
  const drawSetup = setupController(wizard, ui);
  if (state.page === PAGE.MEMBERS) beginSetup(state);
  function reopen() {
    if (state.standalone) return dialog.close();
    dialog.close();
    dialog.remove();
    return openTeams(transport, false, panel);
  }
  function problem(message) {
    const error = find('[role=alert]');
    error.textContent = message;
    error.focus();
    if (state.setup) error.scrollIntoView({ block: "nearest" });
  }
  function render() {
    dialog.dataset.inspectTeam = state.editingName || "";
    dialog.classList.toggle('onboarding', Boolean(state.setup));
    if (state.setup) {
      dialog.innerHTML = drawSetup();
      mountZoom(dialog);
      return;
    }
    const { page, editingName, activeTeam, preview, rows, tab } = state;
    const editing = wizard.editing;
    dialog.innerHTML = `<div class="wrap"><div class="row"><h1 id="team-heading">${page === PAGE.SAVED ? 'Team Builder' : editingName ? 'Edit ' + esc(editingName) : 'Build a team'}</h1>
      <div class="tools"><button type="button" data-inspect-open>Inspector</button><button type="button" data-inspect-pick aria-pressed="false" title="Pick an object to inspect">Pick</button>${activeTeam ? `<span class="tag">${esc(activeTeam)} active</span>` : ''}
      ${page === PAGE.SAVED ? iconButton('manage', 'Refresh', 'M20 11a8 8 0 1 0-2 6M20 4v7h-7', 'quiet') : ''}</div></div>
      ${page === PAGE.SAVED || page === PAGE.COMPLETE ? '' : `<nav aria-label="Team setup">${steps.map((s, i) => `<button data-do="step" data-index="${i}" class="${i === page ? 'selected' : i < page ? 'done' : ''}" ${i === page || (!editingName && i > page) || !editing ? 'disabled' : ''}><i>${i < page ? '✓' : i + 1}</i>${s}</button>`).join('<hr>')}</nav>`}
      <main><article>${page === PAGE.SAVED ? list(state) : screens[page](state)}<div role="alert" tabindex="-1"></div></article>
      <footer>${page === PAGE.SAVED ? button('exit', 'Exit', 'quiet') : button('cancel', editing ? 'Cancel' : 'Done', 'quiet')}<div class="grow"></div>
      ${editing ? button('draft', 'Save draft', 'quiet') + (page !== PAGE.MEMBERS ? button('back', 'Back') : '') + button('next', ['Next →', 'Next →', 'Approve & continue →', 'Save team'][page], 'primary') : ''}</footer></main></div>`;
    mountZoom(dialog);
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
    if (state.dirty && !confirm('Discard unsaved team changes?')) return;
    if (state.page === PAGE.SAVED && state.standalone) return exitBuilder();
    if (state.editingName && wizard.editing) return reopen();
    dialog.close();
  }
  function exitBuilder() {
    if (!state.standalone) {
      dialog.close();
      panel?.dispatchEvent(new Event('builder-exit'));
      return;
    }
    if (window.chrome?.webview) window.chrome.webview.postMessage('exit-team-builder');
    else window.close();
  }
  dialog.addEventListener('keydown', (e) => {
    if (panel && e.key === 'Escape' && !e.isComposing && e.target.closest('dialog') === dialog) {
      e.preventDefault();
      if (!dialog.inert) close();
    }
  });
  dialog.addEventListener('cancel', (e) => {
    e.preventDefault();
    if (!dialog.inert) close();
  });
  dialog.addEventListener('close', () => {
    if (currentWizard === wizard) currentWizard = undefined;
    dialog.remove();
  });
  bindEvents(state, ui);

  const showingList = () => dialog.isConnected && dialog.open && !dialog.inert &&
    !state.setup && state.page === PAGE.SAVED && !dialog.querySelector('dialog[open]');
  let checking = false;
  const timer = setInterval(async () => {
    if (checking || !showingList()) return;
    checking = true;
    let snapshot;
    try {
      snapshot = await request('/status');
    } catch {
      return; // Retry next tick without clearing known status.
    } finally {
      checking = false;
    }
    if (!showingList()) return;
    const keys = ['activeTeam', 'activeTeams', 'recoveryTeams', 'recoveryRequired'];
    if (keys.every(key => JSON.stringify(state[key]) === JSON.stringify(snapshot[key]))) return;
    for (const key of keys) state[key] = snapshot[key];
    const scroll = find('article').scrollTop;
    render();
    find('article').scrollTop = scroll;
  }, 3000);
  dialog.addEventListener('close', () => clearInterval(timer), { once: true });

  async function dispatch(control) {
    const action = control.dataset.do,
      i = Number(control.dataset.index);
    const rowIndex = () => Number(control.closest('tr').dataset.row);
    let notice;
    switch (action) {
      case 'exit':
        return exitBuilder();
      case 'cancel':
        return close();
      case 'agents':
        if (await showAgents(dialog, request, state, state.owners, esc)) await reopen();
        return;
      case 'new':
        wizard.start();
        beginSetup(state);
        break;
      case 'import': {
        if (state.dirty && !confirm('Replace your unsaved roster with an imported copy?')) return;
        const picked = await pickLayout(dialog, request, state.directory, esc, detected);
        if (picked) wizard.importLayout(picked);
        break;
      }
      case 'manage':
        if (!state.dirty || confirm('Discard unsaved team changes?')) await reopen();
        return;
      case 'rename':
      case 'delete': {
        const team = state.saved[i];
        const body = { team, action, revision: state.revision };
        if (action === 'rename') {
          const name = prompt('Rename ' + team + ' to', team);
          if (name === null || name.trim() === team) return;
          body.newName = name.trim();
        } else if (!confirm('Delete ' + team + ' and unlink its folders? The profile folder, including chat data, will be permanently deleted after 7 days. Agent records, workspaces and linked folders will be kept.')) return;
        await post('/manage', body);
        await reopen();
        return;
      }
      case 'edit':
        wizard.edit(i);
        break;
      case 'delete-draft':
        if (!confirm('Delete the saved draft? This cannot be undone. Saved teams will be kept.')) return;
        wizard.deleteDraft();
        break;
      case 'resume':
        if (wizard.resume())
          notice = 'The directory changed since this draft. Review the roster before continuing.';
        break;
      case 'draft':
        if (wizard.saveDraft(() => confirm('Replace the previously saved draft?'))) dialog.close();
        return;
      case 'refresh':
        Object.assign(detected, await request('/providers?refresh=true'));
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
      case 'createGroup':
        return createGroup(state, ui);
      case 'renameGroup':
      case 'ungroup': {
        const current = state.groups.find((g) => g.id === i);
        const name = action === 'ungroup' ? '' : prompt('Group name', current?.name ?? '');
        if (name === null) return;
        editGroup(state, action, i, [], name.trim());
        break;
      }
      case 'flat':
        changeManager(state, FLAT);
        break;
      case 'undoChart':
        undoChart(state);
        break;
      case 'write':
        return draftSection(state, ui);
      case 'member':
        wizard.selectSection(i);
        break;
      case 'step':
        await wizard.goTo(i);
        break;
      case 'back':
        await wizard.goTo(state.page - 1);
        break;
      case 'renameWorkspace': {
        const workspace = prompt('Workspace name', state.preview[i].workspace);
        if (workspace === null) return;
        await arrange(state, action, i, { workspace }, () => wizard.refreshPreview());
        break;
      }
      case 'reset':
      case 'undo':
      case 'place':
      case 'swap':
      case 'balanced':
      case 'hierarchy':
      case 'groups':
        await arrange(state, action, i, action === 'place' ? readPosition(dialog) : null, () =>
          wizard.refreshPreview(),
        );
        break;
      case 'next':
        await wizard.advance(approveEdit);
        break;
      case 'deploy':
      case 'launch':
      case 'stop':
        await launchAction(state, ui, action, i);
        return;
      default:
        return;
    }
    render();
    if (action === 'edit') find('.edit-roster [data-field]:enabled')?.focus();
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
  currentWizard = wizard;
  let recovery;
  try {
    if (wizard.restoreCheckpoint(window.sessionStorage)) recovery = 'Restored your unsaved changes after the team switch.';
  } catch (error) {
    recovery = error.message;
  }
  (panel || document.body).append(dialog);
  render();
  if (panel) dialog.show();
  else dialog.showModal();
  if (recovery) problem(recovery);
}
