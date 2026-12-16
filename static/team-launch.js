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
    panel.innerHTML = `<h2>${incoming ? 'Switch from ' + esc(activeTeam) + ' to ' + esc(incoming) + '?' : 'Stop ' + esc(activeTeam) + '?'}</h2>
         ${project ? `<p>Project · ${esc(project.path)}</p>` : ''}
        <p>This closes every terminal in ${esc(activeTeam)}. Save any unfinished work first.</p>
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
  dialog.append(panel);
  panel.showModal();
  await new Promise((resolve) => (panel.onclose = resolve));
  panel.remove();
  return result ? { ...payload, confirm: result } : null;
}

function launchControls(name, index, vacant, activeTeam, localTeam) {
  if (vacant) return '<small>Add a member to launch</small>';
  const running = activeTeam === name;
  if (localTeam) return running ? '<span class="tag">Running here</span>' : '';
  const stop = running ? button('stop', 'Stop team') : '';
  const label = running ? 'Open running team' : activeTeam ? 'Switch team' : 'Launch';
  return stop + button('launch', label, '', `data-index="${index}"`);
}

export function list({ draft, localTeam, saved, directory, activeTeam }) {
  function teamRow(name, index) {
    const { members, vacant } = directory.teams[name];
    const count = Object.keys(members).length;
    const label = esc(name);
    const projects = button(
      'projects',
      'Projects',
      '',
      `data-index="${index}" aria-label="Projects for ${label}"`,
    );
    const edit = button('edit', 'Edit', '', `data-index="${index}" aria-label="Edit ${label}"`);
    return `<div class="row summary">
      <div><b>${label}</b><p>${count} member${count === 1 ? '' : 's'}</p></div>
      <div class="tools">${projects}${edit}${launchControls(name, index, vacant, activeTeam, localTeam)}</div>
    </div>`;
  }
  const actions =
    button('agents', 'Agents') + button('import', 'Import layout') + button('new', 'New team', 'primary');
  return `<div class="row"><h2>Saved teams</h2><div class="tools">${actions}</div></div>
      ${draft ? button('resume', 'Resume draft') : ''}
      ${localTeam ? `<div class="row hint"><p>Keep a separate window open to verify shutdown and switch teams.</p>${button('manage', 'Open team controls')}</div>` : ''}
      ${saved.map(teamRow).join('')}`;
}

export function finish({ preview, imported, team, rows, localTeam, activeTeam, path }) {
  const count = new Set([
    ...preview.map((p) => p.workspace),
    ...(imported?.workspaces || []).map((s) => s.workspace),
  ]).size;
  return `<div class="center"><div class="check">✓</div><h2>${esc(team)} is ready</h2>
      <p>${rows.length} member${rows.length === 1 ? '' : 's'} · ${count} workspace${count === 1 ? '' : 's'} · No project required</p>
      <div class="tools">${button('projects', 'Open project')}${localTeam ? button('manage', 'Open team controls', 'primary') : button('launch', activeTeam && activeTeam !== team.trim() ? 'Switch team' : 'Launch without project', 'primary')}</div><small title="${esc(path)}">Saved to config/teams/${esc(team.trim())}/start.jsonc</small></div>`;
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
  const { dialog, request, post, render, reopen } = ui;
  const { page, team, saved, localTeam } = state;
  const name = action === 'stop' ? null : page === PAGE.COMPLETE ? team.trim() : saved[i];
  let project;
  if (action === 'projects') {
    const choice = await chooseProject(dialog, request, name, localTeam, esc);
    if (choice.changed && page === PAGE.SAVED && !(await refreshLinks(state, request))) return reopen();
    if (!choice.launch) return;
    project = choice.project;
  }
  const { activeTeam } = state;
  const changing = action !== 'manage' && activeTeam && name !== activeTeam;
  const payload = changing ? await reviewStop(ui, activeTeam, name, project) : { name, project };
  if (!payload) return;
  const target = action === 'stop' ? null : window.open('about:blank', '_blank');
  try {
    const route = changing ? '/transition' : action === 'manage' ? '/manager' : '/launch';
    const { port } = await post(route, payload);
    if (action === 'stop') {
      state.activeTeam = null;
      render();
      return;
    }
    const url = `http://127.0.0.1:${port}/${action === 'manage' ? '#teams' : ''}`;
    if (target) {
      target.opener = null;
      target.location.replace(url);
      dialog.close();
    } else location.assign(url);
  } catch (error) {
    target?.close();
    if (changing) {
      state.activeTeam = (await request('')).activeTeam;
      render();
    }
    throw error;
  }
}
