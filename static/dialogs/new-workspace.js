import { el, recipeBadge } from '../dom.js';
import { suggestPaneName } from '../pane-options.js';
import { isBuilder } from '../web-workspaces.js';
import { store, workspace, paneName } from '../workspace-store.js';
import { showModal, closeModal } from './modal.js';

const names = { codex: 'Codex', claude: 'Claude', agy: 'Antigravity' };
const button = text => el('button', { text, attrs: { type: 'button' } });
const field = (title, input) => el('label', { text: title }, input);

export function createWorkspacePicker(dialog, services) {
  const { openRecipe, addCatalogPane, writePaneLayout, transport, applySavedSettings,
    showNotice, savePaneDraft, focusMember } = services;
  return function pick(create = true) {
    if (dialog.open || store.paneLayoutPending) return;
    const { settings, panes, providers = [], catalog, defaultCwd } = store.state;
    const form = dialog.querySelector('form');
    const confirm = form.querySelector('[value="confirm"]');
    const body = form.querySelector('.dialog-body');
    dialog.querySelector('.dialog-title').textContent = create ? 'New workspace' : 'Add pane';
    body.className = 'dialog-body agent-fields workspace-picker';
    body.replaceChildren();
    const name = el('input', { attrs: { maxlength: 40, 'aria-label': 'Workspace name' } });
    const single = button('Single pane'), split = button('Chatroom + AI');
    const modes = el('div', { className: 'starter-row' }, single, split);
    const room = el('input', { attrs: { placeholder: 'Last room or enter #channel', maxlength: 101, list: 'workspace-rooms' } });
    const rooms = el('datalist', { attrs: { id: 'workspace-rooms' } });
    const known = settings.workspaces.map(s => s.sidePane).filter(s => s?.startsWith('chat:')).map(s => s.slice(5));
    for (const value of new Set(['general', ...known.filter(Boolean)])) rooms.append(new Option(value));
    body.append(rooms);
    const folder = el('input');
    folder.value = defaultCwd || '';
    const roomField = field('Chatroom', room), folderField = field('Working folder', folder);
    const browse = button('Browse');
    const folders = el('select', { attrs: { size: 5, 'aria-label': 'Subfolders' } });
    folders.hidden = true;
    const folderGroup = el('div', { className: 'starter-folder' }, folderField, browse, folders);
    async function listFolders(path) {
      browse.disabled = true;
      try {
        const result = await transport.request('/api/workspace-folders', {
          method: 'POST', body: JSON.stringify({ path }),
        });
        folder.value = result.path;
        folders.replaceChildren(new Option('..', result.parent));
        for (const child of result.children) folders.add(new Option(child, result.path.replace(/[\\/]$/, '') + '\\' + child));
        folders.selectedIndex = -1;
        folders.hidden = false;
        update();
      } catch (error) { showNotice(error.message, { kind: 'error' }); }
      finally { browse.disabled = false; }
    }
    browse.onclick = () => {
      if (folders.hidden) listFolders(folder.value.trim());
      else folders.hidden = true;
    };
    folders.onchange = () => listFolders(folders.value);
    const preview = el('div', { className: 'starter-preview' });
    const apps = el('div', { className: 'starter-row' });
    const ai = el('div', { className: 'starter-row' });
    const recipes = el('div', { className: 'starter-row' });
    const currentSide = !create && workspace().sidePane;
    const members = el('details', {}, el('summary', { text: 'Open existing member' }));
    const controls = el('div', { className: 'starter-controls' }, apps, roomField, ai, folderGroup, recipes, members);
    if (currentSide) {
      const remove = button('Remove ' + (currentSide === 'builder' ? 'Team Builder' : 'Chatroom'));
      remove.onclick = () => {
        selected = { kind: 'remove', label: 'Remove pane' };
        update();
        form.requestSubmit(confirm);
      };
      controls.append(remove);
    }
    if (create) body.append(field('Workspace name · optional', name), modes);
    body.append(el('div', { className: 'starter-content' }, controls, preview));
    let selected, paired = false, edited = false, afterClose;
    const builderTab = create && settings.workspaces.find(isBuilder);
    const cards = new Map();
    const channel = () => room.value.trim().replace(/^#/, '').toLowerCase();
    function update() {
      const chat = paired || selected.kind === 'chat';
      const provider = selected.kind === 'provider';
      const label = channel() || 'Chatroom';
      const suggestion = paired ? label + ' + ' + selected.label : chat ? label : selected.label;
      let candidate = suggestion.slice(0, 40);
      for (let i = 2; settings.workspaces.some(s => s.name.toLowerCase() === candidate.toLowerCase()); i++) {
        const suffix = ' ' + i;
        candidate = suggestion.slice(0, 40 - suffix.length) + suffix;
      }
      name.placeholder = candidate;
      if (!edited) name.value = candidate;
      apps.hidden = recipes.hidden = paired;
      members.hidden = paired || members.childElementCount === 1;
      roomField.hidden = !chat;
      folderGroup.hidden = !provider;
      single.setAttribute('aria-pressed', String(!paired));
      split.setAttribute('aria-pressed', String(paired));
      for (const [choice, card] of cards) card.setAttribute('aria-pressed', String(selected === choice));
      preview.hidden = !paired;
      if (paired) preview.replaceChildren(el('span', { text: channel() ? '#' + channel() : label }),
        el('span', { text: selected.label }));
      confirm.textContent = selected.kind === 'recipe' ? 'Continue' : create ? 'Create workspace' : 'Add pane';
      if (currentSide && (chat || selected.kind === 'builder')) confirm.textContent = 'Replace side pane';
      name.disabled = Boolean(builderTab && selected.kind === 'builder');
      if (name.disabled) confirm.textContent = 'Open Team Builder';
      room.setCustomValidity(chat && !/^[a-zA-Z0-9._-]{0,100}$/.test(channel()) ? 'Enter a channel name.' : '');
      folder.setCustomValidity(provider && !folder.value.trim() ? 'Enter a working folder.' : '');
      name.setCustomValidity(create && settings.workspaces.some(s =>
        s.name.toLowerCase() === name.value.trim().toLowerCase()) ? 'That workspace name is in use.' : '');
    }
    function add(group, kind, label, id) {
      const choice = { kind, label, id };
      const card = button(label);
      cards.set(choice, card);
      card.onclick = () => { selected = choice; update(); };
      group.append(card);
      return choice;
    }
    selected = add(apps, 'chat', 'Chatroom');
    add(apps, 'builder', 'Team Builder');
    const available = catalog.some(c => c.id === 'powershell' && c.configurable) ? providers : [];
    const choices = available.map(key => add(ai, 'provider', names[key] || key, key));
    split.disabled = !choices.length;
    if (!choices.length) ai.textContent = 'No installed AI providers available for PowerShell.';
    for (const recipe of catalog) {
      if (recipe.kind !== 'shell' && (store.state.managedTeam || /^member-\d+$/.test(recipe.id))) continue;
      const card = button('Add ' + recipe.label);
      card.dataset.template = recipe.id;
      card.prepend(recipeBadge(recipe));
      card.onclick = () => {
        selected = { kind: 'recipe', label: recipe.label, id: recipe.id };
        update();
        form.requestSubmit(confirm);
      };
      recipes.append(card);
    }
    for (const pane of panes) {
      if (pane.role === 'shell' || !settings.workspaces.some(s => s.layout[pane.id])) continue;
      const card = button([paneName(pane), pane.job_title || pane.role, names[pane.provider] || pane.provider].filter(Boolean).join(' · '));
      card.onclick = () => { afterClose = () => focusMember(pane.id); closeModal(dialog); };
      members.append(card);
    }
    single.onclick = () => { paired = false; update(); };
    split.onclick = () => {
      paired = true;
      if (selected.kind !== 'provider') selected = choices[0];
      update();
    };
    name.onkeydown = event => {
      if (event.key === 'Enter' && !event.isComposing) {
        event.preventDefault();
        (paired ? ai : apps).firstElementChild?.focus();
      }
    };
    name.oninput = () => { edited = true; update(); };
    room.oninput = update;
    folder.oninput = () => { folders.hidden = true; update(); };
    update();
    async function submit(event) {
      if (event.submitter?.value !== 'confirm') return;
      event.preventDefault();
      if (confirm.disabled) return;
      const fullBuilder = create && selected.kind === 'builder';
      const existing = fullBuilder && builderTab;
      const target = create ? existing || { id: crypto.randomUUID(), name: name.value.trim() || name.placeholder, layout: {} } : workspace();
      if (selected.kind === 'recipe') {
        afterClose = () => openRecipe(selected.id, create ? target : null);
        closeModal(dialog);
        return;
      }
      const sidePane = selected.kind === 'builder' ? 'builder' : 'chat:' + channel();
      try {
        await savePaneDraft(form, async () => {
          if (selected.kind === 'provider') {
            await addCatalogPane(target, { template: 'powershell', provider: selected.id,
              cwd: folder.value.trim(), name: suggestPaneName(panes, selected.label),
              ...(paired ? { sidePane } : {}) }, true);
          } else {
            const proposal = structuredClone(settings);
            if (create && !existing) proposal.workspaces.push(target);
            const destination = proposal.workspaces.find(s => s.id === target.id);
            if (fullBuilder) {
              Object.assign(destination, { type: 'web', url: 'termgrid://team-builder' });
            } else if (selected.kind === 'remove') {
              delete destination.sidePane;
              delete destination.sideWidth;
            } else {
              destination.sidePane = sidePane;
              destination.maximized = null;
            }
            proposal.activeWorkspaceId = target.id;
            await writePaneLayout(rev => transport.saveSettings(proposal, rev),
              saved => applySavedSettings(saved.settings, target.id));
          }
        });
      } catch (error) { showNotice(error.message, { kind: 'error' }); }
    }
    function enter(event) {
      if (event.key !== 'Enter' || event.isComposing || ![folder, room].includes(event.target)) return;
      event.preventDefault();
      form.requestSubmit(confirm);
    }
    form.addEventListener('keydown', enter);
    form.addEventListener('submit', submit);
    showModal(dialog, () => {
      form.removeEventListener('keydown', enter);
      form.removeEventListener('submit', submit);
      afterClose?.();
    }, create ? name : apps.firstElementChild);
    if (create) name.select();
  };
}
