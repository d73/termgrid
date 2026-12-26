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
  const steps = [...deployment, { label: 'Confirm workspaces are ready' }];
  const labels = steps.map(step => {
    const row = document.createElement('div');
    const status = document.createElement('b');
    row.append(step.label, status);
    find('section').append(row);
    return status;
  });
  const bar = find('progress');
  bar.max = steps.length;
  function draw(rows, final = 'Pending') {
    const states = [...rows.map(row => row.status), final];
    states.forEach((status, i) => {
      labels[i].textContent = status;
      labels[i].dataset.state = status;
    });
    bar.value = states.filter(s => s === 'Done').length;
    const count = bar.value + ' of ' + steps.length + ' complete';
    if (find('span').textContent !== count) find('span').textContent = count;
    find('pre').textContent = rows.map((row, i) => {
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
    draw(rows, 'Running');
    refreshing = true;
    await refresh();
    draw(rows, 'Done');
  } catch (error) {
    const running = rows.find(row => row.status === 'Running');
    if (!result && running) running.status = 'Failed';
    draw(rows, rows.some(row => row.status === 'Failed') ? 'Pending' : 'Failed');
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
