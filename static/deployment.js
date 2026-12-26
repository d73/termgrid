// The Builder survives the session change. Keep the overlay outside the wizard
// so replacing the team tabs cannot discard a failure or a focused control.
export async function deployWithProgress(ui, payload, refresh) {
  const { deployment, instance, incoming } = payload.confirm;
  const panel = document.createElement('dialog');
  panel.className = 'deployment';
  panel.setAttribute('aria-labelledby', 'deployment-title');
  panel.innerHTML = `<header><strong id="deployment-title"></strong><span role="status"></span></header>
    <progress aria-label="Deployment progress"></progress><section></section>
    <details><summary>More info</summary><pre></pre></details>
    <p role="alert" hidden></p><button hidden>Close</button>`;
  const find = selector => panel.querySelector(selector);
  find('strong').textContent = 'Deploying ' + incoming;
  const steps = [...deployment, { label: 'Refresh workspace tabs' }];
  function addRow(step) {
    const row = document.createElement('div');
    const status = document.createElement('b');
    const title = document.createElement('span');
    title.textContent = step.label;
    row.append(title, status);
    find('section').append(row);
    return { title, status };
  }
  const labels = steps.map(addRow);
  const bar = find('progress');
  bar.max = steps.length;
  const desktop = [{ status: 'Pending' }];
  function draw(rows) {
    const all = [...rows, ...desktop];
    const states = all.map(row => row.status);
    states.forEach((status, i) => {
      labels[i].status.textContent = status;
      labels[i].status.dataset.state = status;
      labels[i].title.textContent = steps[i].label + (all[i].count || '');
    });
    bar.value = states.filter(s => s === 'Done').length;
    const count = bar.value + ' of ' + steps.length + ' complete';
    if (find('span').textContent !== count) find('span').textContent = count;
    find('pre').textContent = all.map((row, i) => {
      const names = row.details?.length ? row.details : Object.values(steps[i].panes || {});
      return [steps[i].label + ' · ' + row.status, ...names.map(name => '  ' + name)].join('\n');
    }).join('\n\n');
  }
  let rows = deployment.map((_, i) => ({ status: i === 0 ? 'Running' : 'Pending' }));
  draw(rows);
  document.body.append(panel);
  panel.oncancel = event => event.preventDefault();
  panel.showModal();
  let result, refreshing = false;
  let polling = true;
  async function poll() {
    if (!polling) return;
    const snapshot = await ui.request("/deployment").catch(() => null);
    if (!polling) return;
    if (snapshot?.instance === instance) {
      rows = snapshot.rows;
      draw(rows);
    }
    setTimeout(poll, 200);
  }
  const first = setTimeout(poll, 180);
  try {
    try {
      result = await ui.request('/transition', payload);
    } finally {
      polling = false;
      clearTimeout(first);
    }
    const deadline = Date.now() + 150000;
    for (;;) {
      const snapshot = await ui.request('/deployment');
      if (snapshot?.instance !== instance) throw new Error('Deployment status changed. Check the workspace.');
      rows = snapshot.rows;
      draw(rows);
      if (snapshot.error) throw new Error(snapshot.error);
      const failed = rows.findIndex(row => row.status === 'Failed');
      if (failed >= 0) throw new Error(steps[failed].label + ' failed. See More info for terminal status.');
      if (rows.every(row => row.status === 'Done')) break;
      if (Date.now() > deadline) throw new Error('Still waiting for terminals. Check their status in the workspace.');
      await new Promise(resolve => setTimeout(resolve, 250));
    }
    desktop[0].status = 'Running';
    draw(rows);
    refreshing = true;
    const workspaces = new Map();
    let opening;
    function append(label) {
      const step = { label };
      steps.push(step);
      labels.push(addRow(step));
      bar.max = steps.length;
      const row = { status: 'Pending' };
      desktop.push(row);
      return row;
    }
    await refresh(({ targets, loading, result }) => {
      if (targets) {
        for (const space of targets) workspaces.set(space.id, append('Load ' + space.name + ' workspace'));
        append('Verify workspace switching and input');
      }
      if (loading) {
        desktop[0].status = 'Done';
        if (opening) {
          opening.status = 'Pending';
          opening.details = ['Waiting for input checks'];
        }
        opening = workspaces.get(loading);
        opening.status = 'Running';
        opening.details = ['Opening workspace'];
      }
      if (result) {
        opening = null;
        const row = workspaces.get(result.target);
        row.status = result.usable ? 'Done' : 'Running';
        row.details = result.waiting.map(name => 'Waiting for ' + name);
        row.count = result.total ? ' · ' + result.count + ' of ' + result.total + ' panes ready' : '';
        desktop.at(-1).status = 'Running';
      }
      draw(rows);
    });
    for (const row of desktop) row.status = 'Done';
    draw(rows);
  } catch (error) {
    const active = refreshing ? desktop : rows;
    for (const row of active) {
      if (row.status !== 'Running') continue;
      row.status = 'Failed';
    }
    draw(rows);
    find('p').textContent = error.message;
    find('p').hidden = false;
    const close = find('button');
    close.hidden = false;
    panel.oncancel = null;
    close.onclick = () => panel.close();
    close.focus();
    await new Promise(resolve => { panel.onclose = resolve; });
    if (!result || refreshing) throw error;
    await refresh();
  } finally {
    panel.remove();
  }
}
