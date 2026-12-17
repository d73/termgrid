import { button, el, recipeBadge, svgIcon } from './dom.js';
import { readingOrder, swap } from './grid.js';
import { paneChoices } from './pane-options.js';
import { store, workspace, layoutStyle, layoutStyles, paneName } from './workspace-store.js';

const quotaReasons = {
  quota: 'Usage limit reached',
  spend_limit: 'Monthly spend limit reached',
  both: 'Usage limit reached. Monthly spend limit also reached.',
};

function renderQuotaBadge(badge, state) {
  const reason = state?.state === 'quota_paused' && Object.hasOwn(quotaReasons, state.reason)
    ? quotaReasons[state.reason] : '';
  badge.hidden = !reason;
  if (!reason) {
    badge.textContent = '';
    delete badge.dataset.tooltip;
    badge.removeAttribute('aria-label');
    return;
  }
  const retry = state.retry_at ? new Date(state.retry_at) : null;
  const time = retry && Number.isFinite(retry.getTime())
    ? new Intl.DateTimeFormat('en-US', { hour: 'numeric', minute: '2-digit' })
      .format(retry).replace(/\s+/g, '').toLowerCase() : '';
  badge.textContent = time ? `⚠ Quota paused · ${time}` : '⚠ Quota paused';
  badge.dataset.tooltip = `Quota paused${time ? ` · retries ~${time}` : ''} · ${reason}`;
  badge.setAttribute('aria-label', badge.dataset.tooltip);
}

export function createTileView(grid, {
  dialogs, pointer, tiles, terminals, mockMode, paneAction, toggleMaximize,
  changeRect, renderPositions, scheduleFit, scheduleSave, setupTerminal, showNotice,
  closeWorkspace, updateTabs, selectChat,
}) {
  const { confirmAction, confirmRestart, paneSettingsDialog, shellDialog } = dialogs;
  const { pointerDrag, pointerResize } = pointer;

  function refreshPaneTitle(pane) {
    const tile = tiles.get(pane.id);
    if (!tile) return;
    tile.querySelector('.tile-title').textContent = paneName(pane);
  }

  function updateQuotaBadge(pane) {
    const badge = tiles.get(pane.id)?.querySelector('.quota-pause');
    if (badge) renderQuotaBadge(badge, pane.quotaPause);
    return badge;
  }

  function positionTiles(space, style, slots) {
    const fixed = style !== 'auto-retile';
    for (const tile of grid.querySelectorAll('.tile')) {
      const id = tile.dataset.pane;
      const rect = space.layout[id];
      if (!rect) continue;
      if (fixed) {
        tile.style.gridColumn = style === 'columns' ? slots.get(id) : 1;
        tile.style.gridRow = style === 'rows' ? slots.get(id) : 1;
      } else {
        tile.style.gridColumn = `${rect.x + 1} / span ${rect.w}`;
        tile.style.gridRow = `${rect.y + 1} / span ${rect.h}`;
      }
      const title = tile.querySelector('.tile-title').textContent;
      const shortcuts = fixed
        ? `Alt and ${style === 'columns' ? 'Left or Right' : 'Up or Down'} arrow keys swap panes`
        : 'Alt and arrow keys move; Alt Shift and arrow keys resize';
      tile.querySelector('.tile-head').setAttribute('aria-label', `${title}: ${shortcuts}`);
    }
  }

  function tileFor(pane) {
    const tile = el('section', { className: 'tile', attrs: { 'data-pane': pane.id } });
    const head = el('header', { className: 'tile-head', attrs: { tabindex: '0' } });
    const recipe = paneChoices(store.state).find(choice => choice.id === pane.template);
    const icon = recipe ? recipeBadge(recipe) : document.createElement('span');
    if (recipe) {
      icon.classList.add('tile-agent-badge');
      icon.dataset.tooltip = recipe.label;
      icon.setAttribute('aria-label', recipe.label);
      icon.setAttribute('role', 'img');
    } else {
      icon.className = 'role-icon';
      icon.append(svgIcon('custom'));
      icon.setAttribute('aria-hidden', 'true');
    }
    const title = el('span', { className: 'tile-title', text: paneName(pane) });
    const readOnly = document.createElement('span');
    readOnly.className = 'read-only';
    readOnly.textContent = 'Read only';
    readOnly.hidden = mockMode;
    const status = document.createElement('span');
    status.className = 'tile-status';
    status.textContent = '●';
    status.dataset.tooltip = pane.status || 'unknown';
    status.tabIndex = 0;
    status.dataset.status = pane.status || 'unknown';
    status.setAttribute('role', 'img');
    status.setAttribute('aria-label', pane.status || 'unknown');
    const quotaPause = el('span', { className: 'quota-pause', attrs: { tabindex: '0', role: 'status' } });
    renderQuotaBadge(quotaPause, pane.quotaPause);
    head.append(icon, title, quotaPause, readOnly, status);
    if (pane.administrator === true) {
      const shield = svgIcon('shield');
      shield.classList.add('admin-badge');
      shield.dataset.tooltip = 'Administrator terminal';
      shield.setAttribute('role', 'img');
      shield.setAttribute('aria-label', 'Administrator terminal');
      shield.removeAttribute('aria-hidden');
      head.append(shield);
    }
    head.append(button('Maximize or restore', 'maximize', () => toggleMaximize(pane.id)));
    if (pane.shellConfig && recipe) head.append(button('Configure pane', 'settings', () => shellDialog(workspace(), recipe, pane)));
    else if (recipe) head.append(button('Configure pane', 'settings', () => paneSettingsDialog(pane)));
    if (pane.status === 'running' || pane.status === 'exited') {
      head.append(button('Restart pane', 'restart', () => confirmRestart(pane)));
    } else if (pane.status !== 'starting') {
      head.append(button('Start pane', 'start', async () => {
        try { await paneAction(pane, 'start'); }
        catch (error) { showNotice(error.message); }
      }));
    }
    head.append(button('Copy output', 'copy', async item => {
      const buffer = terminals.activeBuffer(pane.id);
      const text = tile.querySelector('.managed-view article')?.innerText
        ?? Array.from({ length: buffer.length }, (_, index) => buffer.getLine(index)?.translateToString(true) || '').join('\n');
      try {
        await navigator.clipboard.writeText(text);
        item.replaceChildren(svgIcon('check'));
        item.classList.add('copied');
        clearTimeout(item.copyTimer);
        item.copyTimer = setTimeout(() => {
          item.replaceChildren(svgIcon('copy'));
          item.classList.remove('copied');
        }, 1500);
      } catch { showNotice('Could not copy output. Check clipboard access. (E_CLIPBOARD)'); }
    }));
    head.append(button('Close pane', 'close', () => confirmAction('Close pane?', `Stop ${paneName(pane)}?`, async () => {
      await paneAction(pane, 'stop');
    }), true));
    head.addEventListener('dblclick', () => toggleMaximize(pane.id));
    head.addEventListener('pointerdown', event => pointerDrag(event, pane, tile, head));
    head.addEventListener('keydown', event => {
      if (event.key.toLowerCase() === 'f' && !event.altKey && !event.ctrlKey && !event.metaKey) {
        event.preventDefault();
        toggleMaximize(pane.id);
        return;
      }
      if (!event.altKey || !event.key.startsWith('Arrow')) return;
      event.preventDefault();
      const space = workspace(), style = layoutStyle(space);
      const dx = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0;
      const dy = event.key === 'ArrowDown' ? 1 : event.key === 'ArrowUp' ? -1 : 0;
      if (style !== 'auto-retile') {
        if (event.shiftKey) {
          showNotice(`Pane sizes are equal in ${layoutStyles[style][0]} mode.`);
          return;
        }
        const offset = style === 'columns' ? dx : dy;
        if (!offset) return;
        const ordered = readingOrder(space.layout);
        const other = ordered[ordered.indexOf(pane.id) + offset];
        if (!other) return;
        space.layout = swap(space.layout, pane.id, other);
        renderPositions();
        head.scrollIntoView({ block: 'nearest', inline: 'nearest' });
        scheduleSave();
        scheduleFit();
        return;
      }
      const rect = { ...space.layout[pane.id] };
      if (event.shiftKey) {
        rect.w += dx;
        rect.h += dy;
      } else {
        rect.x += dx;
        rect.y += dy;
      }
      changeRect(pane.id, rect);
    });
    const terminal = el('div', { className: 'terminal' });
    tile.append(head, terminal);
    for (const direction of ['n', 'ne', 'e', 'se', 's', 'sw', 'w', 'nw']) {
      const resize = document.createElement('div');
      resize.className = `resize-handle resize-${direction}`;
      resize.addEventListener('pointerdown', event => pointerResize(event, pane.id, direction));
      tile.append(resize);
    }
    grid.append(tile);
    setupTerminal(pane, terminal);
    tiles.set(pane.id, tile);
  }

  function render() {
    grid.replaceChildren();
    updateTabs();
    const chat = workspace().type === 'aiChat';
    selectChat(chat);
    if (chat) return;
    for (const pane of store.state.panes) {
      if (!workspace().layout[pane.id]) continue;
      if (tiles.has(pane.id)) grid.append(tiles.get(pane.id));
      else tileFor(pane);
    }
    for (const tile of grid.querySelectorAll('.tile')) {
      tile.classList.toggle('maximized', tile.dataset.pane === workspace().maximized);
    }
    if (!grid.querySelector('.tile')) {
      const empty = el('div', { className: 'empty-state' });
      const target = workspace();
      const heading = document.createElement('h2');
      heading.textContent = `Add a pane to "${target.name}"`;
      const hint = document.createElement('p');
      hint.textContent = 'Pick a pane to start, or drag an existing pane onto this tab';
      const choices = document.createElement('div');
      choices.className = 'empty-choices';
      for (const choice of paneChoices(store.state)) {
        const card = document.createElement('button');
        card.type = 'button';
        card.className = 'agent-card';
        card.dataset.tooltip = `Add ${choice.label}`;
        card.append(recipeBadge(choice), document.createTextNode(choice.label));
        card.addEventListener('click', () => document.dispatchEvent(new CustomEvent('termgrid:add-pane', { detail: choice.id })));
        choices.append(card);
      }
      empty.append(heading, hint, choices);
      const build = el('button', { className: 'team-build', text: 'Build a team' });
      build.addEventListener('click', () => document.dispatchEvent(new Event('termgrid:build-team')));
      empty.append(build);
      if (store.state.settings.workspaces.length > 1) {
        const cancel = document.createElement('button');
        cancel.type = 'button';
        cancel.className = 'empty-cancel';
        cancel.textContent = 'Cancel';
        cancel.dataset.tooltip = 'Close empty tab';
        cancel.addEventListener('click', () => closeWorkspace(target));
        empty.append(cancel);
      }
      grid.append(empty);
    }
    renderPositions();
    scheduleFit();
  }

  return { render, tileFor, positionTiles, refreshPaneTitle, updateQuotaBadge };
}
