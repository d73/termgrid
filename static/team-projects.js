// A link is remembered. Directory access is selected again for each launch.
export async function chooseProject(dialog, request, team, localTeam, esc) {
  const panel = document.createElement('dialog');
  panel.className = 'writing projects';
  panel.setAttribute('aria-labelledby', 'project-heading');
  const refresh = () => request('/projects?team=' + encodeURIComponent(team));
  let state = await refresh(), busy = false, changed = false, launch = false, project = null;
  let form, selected;
  const find = selector => panel.querySelector(selector);
  const button = (action, text, index = '', primary = false) =>
    `<button data-action="${action}" data-index="${index}" class="${primary ? 'primary' : ''}">${esc(text)}</button>`;
  function view(heading, content, footer) {
    panel.innerHTML = `<h2 id="project-heading">${esc(heading)}</h2>${content}
      <div role="alert"></div><div class="tools bottom">${footer}</div>`;
    panel.scrollTop = 0;
  }

  function list() {
    const canLaunch = !localTeam && state.activeTeam !== team;
    const links = [], recent = [];
    state.items.forEach((item, index) => {
      const linked = item.teams.includes(team);
      const actions = linked ? button('unlink', 'Unlink', index) +
        (!item.available ? button('locate', 'Locate', index) : canLaunch ? button('review', 'Review access', index, true) : '')
        : item.available ? button('link', 'Link project', index) : '';
      (linked ? links : recent).push(`<div class="row summary">
        <div class="grow"><b>${esc(item.name)}</b>${item.available ? '' : ' · Folder unavailable'}
        <small>${esc(item.path)}</small><small>${esc(item.teams.join(' · '))}</small></div>
        <div class="tools">${actions}</div></div>`);
    });
    view('Projects for ' + team, `
      <p>Link folders now. Choose one for access when you launch.</p>
      ${canLaunch ? '' : '<p>Use separate team controls and stop this team to change access. Running sessions keep their current access.</p>'}
      <div class="tools top">${button('create','New project')}${button('open','Open existing folder')}</div>
      <h3>Linked to this team</h3>${links.join('') || '<p>No linked projects yet.</p>'}
      ${recent.length ? '<h3>Recent projects from other teams</h3>' + recent.join('') : ''}`,
      button('close','Close') + '<div class="grow"></div>' + (canLaunch ? button('skip','Continue without project') : ''));
  }

  function edit(action, item) {
    form = action;
    selected = item;
    const create = action === 'create', locate = action === 'locate';
    view(create ? 'New project' : locate ? 'Locate ' + item.name : 'Open existing folder', `
      <p>${create ? 'Enter the full path for the new folder. Its parent must already exist.' :
        locate ? 'This updates the folder for ' + esc(item.teams.join(', ')) + '.' :
        'Link a local folder to ' + esc(team) + '. Its files stay in place.'}</p>
      ${create ? '<label>Project name<input name="name" maxlength="100" autocomplete="off"></label>' : ''}
      <label>Folder path<input name="path" autocomplete="off" spellcheck="false" placeholder="C:&#92;Projects&#92;Atlas"></label>`,
      button('back','Cancel') + '<div class="grow"></div>' +
      button('save', create ? 'Create and link' : locate ? 'Update folder' : 'Link folder', '', true));
    find('input').focus();
  }

  async function save(data) {
    await request('/projects', {team, revision: state.revision, ...data});
    changed = true;
    state = await refresh();
    list();
  }

  function access() {
    view('Launch ' + team + ' with ' + project.name + '?', `
      <p>Each listed agent gets this additional folder for this session. Access can include writing files.</p>
      <div class="scope"><b>${esc(project.path)}</b></div>
      <h3>Agent working folders</h3>
      ${project.agents.map(agent => `<div class="summary"><b>${esc(agent.name)}</b> · ${esc(agent.provider)}
        <small>${esc(agent.cwd)}</small>${agent.extra.map(p => '<small>Additional folder · ' + esc(p) + '</small>').join('')}</div>`).join('')}
      <p>TermGrid uses --add-dir. Provider permissions still apply. Shells receive no additional access.</p>`,
      button('back','Back') + '<div class="grow"></div>' +
      button('launch', state.activeTeam ? 'Review switch' : 'Launch with project', '', true));
  }

  panel.onkeydown = event => event.stopPropagation();
  panel.oncancel = event => { if (busy) event.preventDefault(); };
  panel.onclick = async event => {
    event.stopPropagation();
    const control = event.target.closest('button');
    if (!control || busy) return;
    const {action, index} = control.dataset;
    const item = state.items[index];
    if (action === 'close') return panel.close();
    if (action === 'back') return list();
    if (['create','open','locate'].includes(action)) return edit(action, item);
    if (action === 'skip' || action === 'launch') {
      launch = true;
      if (action === 'skip') project = null;
      return panel.close();
    }
    busy = true;
    panel.inert = true;
    try {
      if (action === 'save') {
        const path = find('[name=path]').value.trim();
        if (!path) throw new Error('Enter the full folder path.');
        if (form === 'create') {
          const name = find('[name=name]').value.trim();
          if (!name) throw new Error('Enter a project name.');
          const normalized = path.replaceAll('/', '\\').replace(/\\+$/, '');
          if (confirm('Create this new folder and link it to ' + team + '?\n' + normalized))
            await save({action:'create', name, path:normalized, confirmCreate:normalized});
        } else if (form === 'locate') {
          if (confirm('Update the folder for ' + selected.teams.join(', ') + '?\n' + path))
            await save({action:'locate', path:selected.path, replacement:path});
        } else await save({action:'link', path});
      }
      if (action === 'link' || action === 'unlink') {
        if (action === 'unlink' && !confirm('Unlink ' + item.name + ' from ' + team + '? Files will stay in place.')) return;
        await save({action, path:item.path});
      }
      if (action === 'review') {
        project = await request('/project-review', {team, path:item.path});
        access();
      }
    } catch (error) {
      find('[role=alert]').textContent = error.message;
    } finally {
      busy = false;
      panel.inert = false;
    }
  };
  dialog.append(panel);
  list();
  panel.showModal();
  await new Promise(resolve => { panel.onclose = resolve; });
  panel.remove();
  return {changed, launch, project};
}
