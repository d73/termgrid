import { el } from '../dom.js';
import { paneChoices } from '../pane-options.js';
import { store, paneName, workspace } from '../workspace-store.js';
import { showModal } from './modal.js';

export function createNicknameDialog(dialog, services) {
  const { paneDialogField, submitPaneDialogOnEnter, savePaneDraft, writePaneLayout,
    transport, applySavedSettings, showNotice } = services;
  return pane => {
    if (dialog.open || store.paneLayoutPending) return;
    const form = dialog.querySelector('form');
    const body = form.querySelector('.dialog-body');
    form.querySelector('.dialog-title').textContent = 'Agent nickname';
    body.replaceChildren();
    body.className = 'dialog-body agent-fields';
    const input = paneDialogField(body, 'Nickname', document.createElement('input'));
    input.maxLength = 80;
    input.placeholder = pane.title;
    const labels = store.state.settings.paneNicknames || {};
    input.value = Object.hasOwn(labels, pane.id) ? labels[pane.id] : '';
    body.append(el('small', { text: 'Chat handle stays @' + pane.title + '. Clear to remove the nickname.' }));
    const confirm = form.querySelector('[value="confirm"]');
    confirm.textContent = 'Apply';
    const removeEnter = submitPaneDialogOnEnter(form, confirm);
    let saved;
    async function submit(event) {
      if (event.submitter?.value !== 'confirm') return;
      event.preventDefault();
      if (confirm.disabled) return;
      const settings = structuredClone(store.state.settings);
      const nickname = input.value.trim();
      settings.paneNicknames = { ...settings.paneNicknames, [pane.id]: nickname };
      if (!nickname || nickname === pane.title) delete settings.paneNicknames[pane.id];
      try {
        await savePaneDraft(form, () => writePaneLayout(
          revision => transport.saveSettings(settings, revision),
          updated => { saved = updated.settings; },
        ));
      } catch (error) {
        showNotice(error.message, { kind: 'error' });
      }
    }
    form.addEventListener('submit', submit);
    showModal(dialog, () => {
      removeEnter();
      form.removeEventListener('submit', submit);
      if (saved) applySavedSettings(saved, workspace().id);
    }, input);
    input.select();
  };
}

export function createPaneSettingsDialog(dialog, { transport, showNotice, writePaneLayout, paneDialogField, addJobTitleField, submitPaneDialogOnEnter, savePaneDraft, applyUpdatedPane }) {
  function paneSettingsDialog(pane) {
    dialog.querySelector('.dialog-title').textContent = 'Configure pane';
    const body = dialog.querySelector('.dialog-body');
    body.replaceChildren();
    body.className = 'dialog-body agent-fields';
    const paneIdentity = el('div', { className: 'pane-configure-identity' });
    body.append(paneIdentity);
    const name = paneDialogField(paneIdentity, 'Pane name', document.createElement('input'));
    name.required = true;
    name.maxLength = 80;
    name.addEventListener('input', () => {
      name.setCustomValidity(name.value !== paneName(pane) && /\s/.test(name.value)
        ? 'Pane names cannot contain spaces.' : '');
    });
    name.value = paneName(pane);
    name.readOnly = !!store.state.managedTeam && pane.role !== 'shell';
    const selectedRecipe = paneChoices(store.state).find(choice => choice.id === pane.template);
    const recipe = paneDialogField(paneIdentity, 'Recipe', document.createElement('input'));
    recipe.value = selectedRecipe?.label || pane.template;
    recipe.readOnly = true;

    const form = dialog.querySelector('form');
    const confirm = dialog.querySelector('[value="confirm"]');
    confirm.textContent = 'Apply';
    let submitting = false;
    const title = addJobTitleField(body, () => { confirm.disabled = submitting || title.blocked; });
    title.setRecipe(selectedRecipe, pane.job_title, true);
    confirm.disabled = title.blocked;
    if (selectedRecipe?.usesJobTitle) {
      body.append(el('small', { className: 'agent-preview', text: 'Changes apply when this pane is next started.' }));
    }
    const removeEnterListener = submitPaneDialogOnEnter(form, confirm, title.flagInvalid);
    const submit = async event => {
      if (event.submitter?.value !== 'confirm') return;
      event.preventDefault();
      if (submitting || title.blocked || confirm.disabled || !name.reportValidity()) return;
      submitting = true;
      try {
        const changes = { name: name.value };
        if (!title.select.disabled) changes.job_title = title.select.value;
        await savePaneDraft(form, () => writePaneLayout(
          revision => transport.updateLayoutPane(pane.id, changes, revision),
          updated => applyUpdatedPane(pane, updated),
        ));
        showNotice('Pane settings saved to this profile.');
      } catch (error) {
        submitting = false;
        if (dialog.open) confirm.disabled = title.blocked;
        showNotice(error.message || 'Could not apply pane settings. Try again. (E_PANE_UPDATE)', { kind: 'error' });
      }
    };
    form.addEventListener('submit', submit);
    showModal(dialog, () => {
      form.removeEventListener('submit', submit);
      removeEnterListener();
    }, name);
    name.select();
  }

  return paneSettingsDialog;
}
