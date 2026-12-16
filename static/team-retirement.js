// Retirement is separate from editing a roster. Never accept a user-supplied archive name or path.
export async function showAgents(dialog, request, snapshot, owners, esc) {
  const panel = document.createElement('dialog');
  panel.className = 'writing retirement';
  panel.setAttribute('aria-labelledby', 'agent-heading');
  dialog.append(panel);
  let busy = false, changed = false, review;
  const {directory, revision, activeTeam} = snapshot;
  const entries = Object.entries(directory.agents);
  const names = entries.filter(([,a]) => a.status !== 'retired');
  const history = entries.filter(([,a]) => a.status === 'retired').reverse();
  const find = selector => panel.querySelector(selector);

  function roster() {
    panel.innerHTML = `<div class="row"><h2 id="agent-heading">Agents</h2><button data-close>Close</button></div>
      <p>Names stay fixed until retirement. Stop a running team before retiring a member.</p>
      <div class="current-agents">${names.map(([name, agent], i) => {
        const owner = owners.get(name), running = owner && activeTeam === owner;
        return `<div class="row summary"><div class="grow"><b>${esc(name)}</b>
          <p>${esc(owner || 'Unassigned')} · ${agent.status === 'on_leave' ? 'On leave' : running ? 'Running team' : 'Active'}</p></div>
          <button data-index="${i}" aria-label="Retire ${esc(name)}" ${running ? 'disabled' : ''}>Retire</button></div>`;
      }).join('') || '<p>No current agents.</p>'}</div>
      ${history.length ? '<h3>Retirement history</h3>' : ''}
      ${history.map(([key, a]) => `<details><summary>${esc(a.originalName || key)} (Retired) · ${esc(a.retiredAt?.slice(0,10) || 'Date unknown')}</summary>
        <p>${esc(a.lastTeam || 'Unassigned')} · ${esc(key)}</p>${a.approvedText ? `<pre>${esc(a.approvedText)}</pre>` : ''}</details>`).join('')}
      <div role="alert"></div>`;
  }

  function confirmView() {
    const {agent, team, reports, vacant, folders} = review;
    const eligible = folders.some(f => !f.keep);
    panel.innerHTML = `<h2 id="agent-heading">Retire ${esc(agent)}?</h2>
      <p>This permanently archives ${esc(agent)}${team ? ' and removes them from ' + esc(team) : ''}. You can reuse the name with fresh local folders.</p>
      ${vacant ? '<p>Add a new member before launching this team again.</p>' : ''}
      ${reports.length ? `<p>${esc(reports.join(', '))} will report directly to you.</p>` : ''}
      <p>TermGrid will update the roster and reporting lines. Your agreement and custom instructions stay intact.</p>
      ${review.reviewSections?.length ? `<p>Review mentions of ${esc(agent)} in ${esc(review.reviewSections.join(', '))} before launch.</p>` : ''}
      <p>Retirement leaves aiChat history and permissions unchanged.</p>
      <h3>Local folders</h3>
      ${folders.map(f => `<div class="folder"><code>${esc(f.path)}</code><small>${esc(f.keep || f.files + (f.files === 1 ? ' file' : ' files'))}</small></div>`).join('')}
      ${eligible ? '<label class="tools"><input type="checkbox"> Permanently delete verified folders and their contents</label>' : ''}
      <label>Type <b>${esc(agent)}</b> to confirm<input type="text" autocomplete="off" spellcheck="false"></label>
      <div role="alert"></div><div class="tools"><div class="grow"></div><button data-back>Cancel</button>
      <button class="primary" disabled>Retire permanently</button></div>`;
    const input = find('[type=text]');
    input.oninput = () => { find('.primary').disabled = input.value !== agent; };
    input.focus();
  }

  panel.onkeydown = event => event.stopPropagation();
  panel.oncancel = event => { if (busy) event.preventDefault(); };
  panel.onclick = async event => {
    event.stopPropagation();
    const button = event.target.closest('button');
    if (!button || busy) return;
    if (button.hasAttribute('data-close')) return panel.close();
    if (button.hasAttribute('data-back')) return roster();
    busy = true;
    panel.inert = true;
    try {
      if (button.hasAttribute('data-index')) {
        review = await request('/retire', {name: names[button.dataset.index][0], revision});
        panel.inert = false;
        confirmView();
        return;
      }
      const result = await request('/retire', {name: review.agent, revision, confirm: review,
        typedName: find('[type=text]').value, deleteFolders: !!find('[type=checkbox]')?.checked});
      changed = true;
      panel.innerHTML = `<h2 id="agent-heading">${esc(review.agent)} retired</h2>
        <p>Saved in retirement history as <code>${esc(result.archive)}</code>.</p>
        ${result.cleanup.map(f => `<p>${esc(f.path)} — ${esc(f.deleted ? 'Deleted' : f.keep)}</p>`).join('') || '<p>Local folders left in place.</p>'}
        <div class="tools"><div class="grow"></div><button data-close>Back to teams</button></div>`;
    } catch (error) {
      find('[role=alert]').textContent = error.message;
    } finally {
      busy = false;
      panel.inert = false;
    }
  };
  roster();
  panel.showModal();
  await new Promise(resolve => { panel.onclose = resolve; });
  panel.remove();
  return changed;
}
