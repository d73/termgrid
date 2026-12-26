import { button, el } from './dom.js';
import { store, workspace, addPaneToWorkspace, removePaneFromWorkspace } from './workspace-store.js';

export function createTabBar(tabs, {
  confirmAction, dismissNotice, render, scheduleSave, showNotice, afterPaneMove, refreshTabs,
}) {
  const closed = new Map();
  function closedEntries() {
    return [...closed.values()].sort((a,b)=>a.slot-b.slot);
  }
  function closedWorkspaces() {
    return closedEntries().map(item=>item.space);
  }
  function restoreWorkspace(id, focus = true) {
    const entry = closed.get(id);
    const spaces = store.state.settings.workspaces;
    if (!entry || spaces.some(space=>space.id===id)) return;
    const current = workspace();
    closed.delete(id);
    const index = entry.slot - [...closed.values()].filter(item=>item.slot<entry.slot).length;
    const space = entry.space;
    for (const key of Object.keys(space.layout || {})) {
      if (!store.state.panes.some(pane=>pane.id===key)) removePaneFromWorkspace(space,key);
    }
    spaces.splice(Math.min(index,spaces.length), 0, space);
    if (entry.notice?.isConnected) dismissNotice(entry.notice);
    selectWorkspace(spaces.indexOf(focus ? space : current));
    window.dispatchEvent(new Event('workspace-history'));
  }

  function selectWorkspace(index) {
    store.revealedWorkspaceId = null;
    store.editingWorkspaceId = null;
    store.selected = index;
    store.state.settings.activeWorkspaceId = workspace().id;
    if (!store.layoutConflict) scheduleSave();
    render();
  }

  function updateTabs() {
    if (store.editingWorkspaceId) return;
    tabs.replaceChildren();
    store.state.settings.workspaces.forEach((space, index) => {
      const tab = el('div', {
        className: 'tab',
        attrs: { role: 'button', tabindex: '0', draggable: 'true', 'data-workspace-index': String(index) },
      });
      tab.dataset.inspectWorkspace = space.id;
      const paneIds = Object.keys(space.layout);
      const paneStates = paneIds.map(id => store.state.panes.find(p => p.id === id)?.status);
      const dot = el('span', { className: 'tab-status' });
      dot.dataset.status = !paneIds.length ? 'empty' : paneStates.every(status => status === 'running') ? 'running' : 'attention';
      dot.setAttribute('aria-hidden', 'true');
      const label = el('span', { className: 'tab-label', text: space.name });
      tab.append(dot, label);
      const web = space.type === 'web';
      if (web) tab.dataset.web = 'true';
      tab.setAttribute('aria-selected', String(index === store.selected));
      const activate = () => {
        if (store.selected !== index) {
          selectWorkspace(index);
          return;
        }
        store.revealedWorkspaceId = space.id;
        (refreshTabs || updateTabs)();
        tabs.querySelector(`[data-workspace-index="${index}"]`)?.focus();
      };
      label.addEventListener('click', activate);
      tab.addEventListener('click', event => { if (event.target === tab || event.target === dot) activate(); });
      const chat = space.url === 'termgrid://aichat';
      if (store.revealedWorkspaceId === space.id || (chat && index === store.selected)) {
        tab.append(button(chat ? 'Rename workspace (F2)' : 'Rename tab (F2)', 'edit', () => beginTabRename(space)));
      }
      if (store.revealedWorkspaceId === space.id) {
        const action = store.state.settings.workspaces.length === 1 ? 'Close TermGrid' : 'Close tab';
        tab.append(button(action, 'close', () => closeWorkspace(space), true));
      }
      tab.addEventListener('dragstart', event => {
        event.dataTransfer.setData('application/x-termgrid-tab', String(index));
        event.dataTransfer.effectAllowed = 'move';
      });
      tab.addEventListener('keydown', event => {
        if (event.target !== tab) return;
        if (event.key === 'F2') {
          event.preventDefault();
          beginTabRename(space);
          return;
        }
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          activate();
          return;
        }
        if (!event.altKey || !event.shiftKey || !['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
        const target = index + (event.key === 'ArrowLeft' ? -1 : 1);
        if (target < 0 || target >= store.state.settings.workspaces.length) return;
        event.preventDefault();
        const active = workspace();
        const [moved] = store.state.settings.workspaces.splice(index, 1);
        store.state.settings.workspaces.splice(target, 0, moved);
        store.selected = store.state.settings.workspaces.indexOf(active);
        scheduleSave();
        render();
        tabs.children[target].focus();
      });
      tab.addEventListener('dragover', event => {
        if (web && !event.dataTransfer.types.includes('application/x-termgrid-tab')) return;
        event.preventDefault();
        tab.classList.add('drop-target');
      });
      tab.addEventListener('dragleave', () => tab.classList.remove('drop-target'));
      tab.addEventListener('drop', event => {
        event.preventDefault();
        tab.classList.remove('drop-target');
        const fromTab = event.dataTransfer.getData('application/x-termgrid-tab');
        if (fromTab !== '') {
          const from = Number(fromTab);
          if (!Number.isInteger(from) || from < 0 || from >= store.state.settings.workspaces.length || from === index) return;
          const active = workspace();
          const [moved] = store.state.settings.workspaces.splice(from, 1);
          store.state.settings.workspaces.splice(index, 0, moved);
          store.selected = store.state.settings.workspaces.indexOf(active);
          scheduleSave();
          render();
          return;
        }
        const id = event.dataTransfer.getData('text/plain');
        if (web || !id || !workspace().layout[id] || index === store.selected) return;
        removePaneFromWorkspace(workspace(), id);
        addPaneToWorkspace(space, id);
        if (afterPaneMove()) return;
        scheduleSave();
        render();
      });
      tabs.append(tab);
    });
  }

  function beginTabRename(space) {
    const index = store.state.settings.workspaces.indexOf(space);
    if (index < 0) return;
    if (store.selected !== index) selectWorkspace(index);
    store.revealedWorkspaceId = space.id;
    store.editingWorkspaceId = space.id;
    const tab = tabs.querySelector(`[data-workspace-index="${index}"]`);
    if (!tab) {
      store.editingWorkspaceId = null;
      return;
    }
    tab.draggable = false;
    tab.replaceChildren();
    const input = document.createElement('input');
    input.className = 'tab-rename';
    input.value = space.name;
    input.maxLength = 40;
    input.setAttribute('aria-label', 'Tab name');
    const finish = save => {
      const name = input.value.trim();
      if (save && name.includes('${')) {
        input.setCustomValidity('Choose a workspace name without ${.');
        input.reportValidity();
        return;
      }
      if (save && store.state.settings.workspaces.some(other =>
        other !== space && other.name.normalize('NFKC').toLowerCase() === name.normalize('NFKC').toLowerCase())) {
        input.setCustomValidity('That workspace name is in use. Choose another name.');
        input.reportValidity();
        return;
      }
      if (save && !name) {
        input.setCustomValidity('Enter a workspace name.');
        input.reportValidity();
        return;
      }
      if (save) {
        space.name = name;
        scheduleSave();
      }
      store.editingWorkspaceId = null;
      store.revealedWorkspaceId = null;
      (refreshTabs || updateTabs)();
      tabs.querySelector(`[data-workspace-index="${index}"]`)?.focus();
    };
    input.addEventListener('input', () => input.setCustomValidity(''));
    input.addEventListener('keydown', event => {
      event.stopPropagation();
      if (event.key === 'Enter') {
        event.preventDefault();
        finish(true);
      }
      if (event.key === 'Escape') {
        event.preventDefault();
        finish(false);
      }
    });
    const save = button('Save tab name', 'check', () => finish(true));
    save.classList.add('primary-action');
    tab.append(input, button('Cancel rename', 'close', () => finish(false)), save);
    input.focus();
    input.select();
  }

  function closeWorkspace(space, automatic = false) {
    const spaces = store.state.settings.workspaces;
    if (!spaces.includes(space)) return;
    if (spaces.length === 1) {
      window.close();
      if (!window.closed && history.length > 1) showNotice('Use Alt+F4 to close the TermGrid window.');
      return;
    }
    const remove = () => {
      const index = store.state.settings.workspaces.indexOf(space);
      if (index < 0 || store.state.settings.workspaces.length <= 1) return;
      const active = workspace(), wasSelected = active === space;
      let slot = index;
      for (const gap of closedEntries()) {
        if (gap.slot <= slot) slot++;
      }
      closed.set(space.id,{space,slot});
      store.state.settings.workspaces.splice(index, 1);
      store.selected = wasSelected ? Math.min(index, store.state.settings.workspaces.length - 1) : store.state.settings.workspaces.indexOf(active);
      store.state.settings.activeWorkspaceId = workspace().id;
      store.revealedWorkspaceId = null;
      scheduleSave();
      render();
      if (space.type !== 'web' && !Object.keys(space.layout).length) {
        const notice = showNotice(`Closed tab “${space.name}”`);
        const undo = notice.querySelector('.notice-undo');
        undo.hidden = false;
        closed.get(space.id).notice = notice;
        undo.onclick = () => restoreWorkspace(space.id,false);
      }
    };
    if (automatic) return remove();
    if (space.type === 'web') {
      confirmAction(`Close tab “${space.name}”?`, 'This closes the page and removes its workspace from this session.', remove, { destructiveLabel: 'Close tab' });
    } else if (Object.keys(space.layout).length) confirmAction(`Close tab “${space.name}”?`, 'The tab and layout will be removed. Its panes will no longer appear in a tab.', remove, { destructiveLabel: 'Close tab', enterConfirms: true });
    else remove();
  }

  document.addEventListener('pointerdown', event => {
    // Rebuilding the strip on pointerdown would remove a tool tab before click.
    if (!store.revealedWorkspaceId || event.target.closest('.tab[data-workspace-index],.settings-workspace,.theme-editor-tab')) return;
    store.editingWorkspaceId = null;
    store.revealedWorkspaceId = null;
    (refreshTabs || updateTabs)();
  });
  document.addEventListener('keydown', event => {
    if (event.key !== 'Escape') return;
    if (store.revealedWorkspaceId && !store.editingWorkspaceId) {
      event.stopPropagation();
      store.revealedWorkspaceId = null;
      (refreshTabs || updateTabs)();
    }
  }, true);

  function desktopActions(tab, space, close, last) {
    tab.dataset.workspaceIndex = String(store.selected);
    const reveal = () => {
      store.revealedWorkspaceId = space.id;
      refreshTabs();
      tabs.querySelector('[aria-selected="true"]')?.focus();
    };
    tab.onclick = event => {
      if (!event.target.closest('button,input')) reveal();
    };
    tab.addEventListener('keydown', event => {
      if (event.target !== tab) return;
      if (event.key === 'F2') beginTabRename(space);
      else if (event.key === 'Enter' || event.key === ' ') reveal();
      else return;
      event.preventDefault();
    });
    if (store.revealedWorkspaceId !== space.id) return;
    const action = last ? 'Close TermGrid' : 'Close tab';
    tab.append(
      button('Rename tab (F2)', 'edit', () => beginTabRename(space)),
      button(action, 'close', () => confirmAction(action + '?',
        last ? 'This closes the last workspace and exits TermGrid.' : 'Close this workspace for this session?',
        () => store.layoutWrites.then(close), { destructiveLabel: action }), true),
    );
  }

  return { updateTabs, closedWorkspaces, restoreWorkspace, closeWorkspace, desktopActions, editing: () => Boolean(store.editingWorkspaceId) };
}
