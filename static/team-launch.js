import { PAGE } from './team-model.js';
import { chooseProject } from './team-projects.js';
import { button, esc } from './team-ui.js';

async function reviewStop({ dialog, request }, activeTeam, incoming, project) {
  const payload = { outgoing: activeTeam, incoming, project };
  const panel = document.createElement('dialog');
  panel.className = 'writing shutdown';
  panel.setAttribute('aria-label', 'Review sessions');
  const refresh = async () => {
    const confirm = await request('/transition', payload);
    if (!dialog.open) return;
    const sessions = confirm.sessions.panes;
    if (!activeTeam && !sessions.length) {
      result = confirm;
      return;
    }
    const source = esc(activeTeam || 'this layout');
    panel.innerHTML = `<h2>${incoming ? 'Switch from ' + source + ' to ' + esc(incoming) + '?' : 'Stop ' + source + '?'}</h2>
         ${project ? `<p>Project · ${esc(project.path)}</p>` : ''}
        <p>This closes every terminal in ${source}. Save any unfinished work first.</p>
        <div class="scroll">${
          sessions
            .map(
              (p) => `<div class="row"><b>${esc(p.name)}</b>
        <span>${esc(p.status === 'running' ? 'Running · Activity unknown' : p.status[0].toUpperCase() + p.status.slice(1))}</span></div>`,
            )
            .join('') || '<p>No terminal sessions</p>'
        }</div>
        <p>${incoming ? esc(incoming) + ' passed preflight. It will start only after shutdown is verified.' : 'Your roster and settings will be kept.'}</p>
        <div role="alert"></div><div class="tools">${button('cancel', 'Cancel', 'quiet')}${button('wait', 'Wait and recheck')}
        <div class="grow"></div>${button('stop', incoming ? 'Stop and switch' : 'Stop team', 'primary')}</div>`;
    panel.onclick = async (e) => {
      e.stopPropagation();
      const action = e.target.dataset.do;
      if (action === 'cancel') return panel.close();
      if (!['wait', 'stop'].includes(action)) return;
      panel.querySelectorAll('button').forEach((b) => (b.disabled = true));
      if (action === 'stop') {
        result = confirm;
        panel.close();
        return;
      }
      try {
        await refresh();
      } catch (err) {
        panel.querySelector('[role=alert]').textContent = err.message;
        panel.querySelectorAll('button:not(.primary)').forEach((b) => (b.disabled = false));
      }
    };
  };
  let result = null;
  dialog.inert = true;
  try {
    await refresh();
  } finally {
    dialog.inert = false;
  }
  if (result) return { ...payload, confirm: result };
  dialog.append(panel);
  panel.showModal();
  await new Promise((resolve) => (panel.onclose = resolve));
  panel.remove();
  return result ? { ...payload, confirm: result } : null;
}

function launchControls(name, index, activeTeam, allOnLeave, standalone) {
  const running = activeTeam === name;
  if (running && standalone) return '<span class="tag">Running</span>';
  if (running) return '<span class="tag">Running here</span>' + button('stop', 'Stop team');
  if (allOnLeave) return '<small>All members on leave</small>';
  if (standalone && activeTeam) return '<small>Close the running team to deploy</small>';
  return button('deploy', 'Deploy', 'primary', `data-index="${index}" aria-label="Deploy ${esc(name)}"`);
}

export function list({ draft, saved, directory, activeTeam, recoveryRequired, standalone }) {
  function teamRow(name, index) {
    const { members } = directory.teams[name];
    const count = Object.keys(members).length;
    const allOnLeave = Object.keys(members).every(agent => directory.agents[agent].status === 'on_leave');
    const label = esc(name);
    const projects = button(
      'projects',
      'Projects',
      '',
      `data-index="${index}" aria-label="Projects for ${label}"`,
    );
    const edit = button('edit', 'Edit', '', `data-index="${index}" aria-label="Edit ${label}"`);
    const manage = activeTeam === name ? '' : ['Rename', 'Delete'].map(action =>
      button(action.toLowerCase(), action, 'quiet', `data-index="${index}" aria-label="${action} ${label}"`)).join('');
    return `<div class="row summary team-entry">
      <div><b>${label}</b><p>${count} member${count === 1 ? '' : 's'}</p></div>
      <div class="tools">${standalone ? "" : projects}${edit}${manage}${launchControls(name, index, activeTeam, allOnLeave, standalone)}</div>
    </div>`;
  }
  const actions =
    button('agents', 'Agents') + button('import', 'Import layout') + button('new', 'Create team', 'primary');
  return `<div class="row"><h2>Saved teams</h2><div class="tools">${actions}</div></div>
      ${recoveryRequired ? '<p role="alert">Previous team shutdown unverified. Check its sessions before launching agents or editing teams.</p>' : ''}
      ${draft ? button('resume', 'Resume draft') : ''}
      ${standalone ? '<label class="chat-first"><input type="checkbox" checked data-chat-first> Open aiChat as the first workspace</label>' : ''}
      ${saved.map(teamRow).join('') || '<p>No saved teams yet. Create a team or import a layout to get started.</p>'}`;
}

export function finish({ standalone, preview, imported, team, rows, activeTeam, path }) {
  if (activeTeam === team.trim()) {
    return `<div class="center"><h2>${esc(team)} saved</h2>
      <p>Stop this team, then launch it again to apply changes.</p>
      <div class="tools">${button('stop', 'Stop team', 'primary')}</div></div>`;
  }
  if (rows.every(row => row.status === 'on_leave')) {
    return `<div class="center"><h2>${esc(team)} saved</h2><p>All members on leave. Return a member before launching.</p></div>`;
  }
  const count = new Set([
    ...preview.map((p) => p.workspace),
    ...(imported?.workspaces || []).map((s) => s.workspace),
  ]).size;
  return `<div class="center"><div class="check">✓</div><h2>${esc(team)} is ready</h2>
      <p>${rows.length} member${rows.length === 1 ? '' : 's'} · ${count} workspace${count === 1 ? '' : 's'} · No project required</p>
      <div class="tools">${standalone ? button('deploy', 'Deploy', 'primary') : ''}${button('projects', 'Open project')}${button('launch', activeTeam && activeTeam !== team.trim() ? 'Switch team' : 'Launch without project', 'primary')}</div><small title="${esc(path)}">Saved to config/teams/${esc(team.trim())}/start.jsonc</small></div>`;
}

async function refreshLinks(state, request) {
  const latest = await request('');
  const { directory } = state;
  if (
    JSON.stringify(latest.directory.teams) !== JSON.stringify(directory.teams) ||
    JSON.stringify(latest.directory.agents) !== JSON.stringify(directory.agents)
  )
    return false;
  Object.assign(state, latest);
  return true;
}

export async function launchAction(state, ui, action, i) {
  const { dialog, request, post, transport, reopen } = ui;
  const { page, team, saved } = state;
  const name = action === 'stop' ? null : page === PAGE.COMPLETE ? team.trim() : saved[i];
  let project;
  if (action === 'projects' || action === 'deploy') {
    const choice = await chooseProject(dialog, request, name, esc, state.detected);
    if (choice.changed && page === PAGE.SAVED && !(await refreshLinks(state, request))) return reopen();
    if (choice.changed && page === PAGE.COMPLETE) state.revision = choice.revision;
    if (!choice.launch) return;
    project = choice.project;
  }
  const { activeTeam } = state;
  if (name === activeTeam) return dialog.close();
  if (state.standalone) {
    const status = ui.find('[role=alert]');
    status.textContent = 'Starting ' + name + '…';
    await post('/deploy', { team: name, project, revision: state.revision,
      chatFirst: ui.find('[data-chat-first]')?.checked ?? true });
    status.textContent = 'Launch requested for ' + name + '. Refresh to check its status.';
    return;
  }
  const payload = await reviewStop(ui, activeTeam, name, project);
  if (!payload) return;
  await post('/transition', payload);
  dialog.inert = true;
  try {
    // The listener stays on this port while the service drains the previous layout.
    const deadline = Date.now() + 45000;
    while (Date.now() < deadline) {
      await new Promise((resolve) => setTimeout(resolve, 300));
      try {
        await transport.bootstrap({ signal: AbortSignal.timeout(2500) });
      } catch {
        if (transport.sessionChanged) return;
        // Shutdown temporarily interrupts requests.
      }
    }
    throw new Error('Could not verify the new session. Reopen TermGrid and check the service log.');
  } finally {
    dialog.inert = false;
  }
}
