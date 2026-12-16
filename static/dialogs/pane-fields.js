import { el } from '../dom.js';
import { workspace } from '../workspace-store.js';
import { closeModal } from './modal.js';

export function createPaneFields(dialog, { applySavedSettings, refreshPaneTitle }) {
  function paneDialogField(body, labelText, node) {
    node.setAttribute('aria-label', labelText);
    body.append(el('label', { text: labelText }, node));
    return node;
  }

  function addAutoStartField(body, checked) {
    const label = document.createElement('label');
    label.className = 'shell-autostart';
    const input = document.createElement('input');
    input.type = 'checkbox';
    input.checked = checked;
    label.append(input, document.createTextNode(' Start automatically when TermGrid starts'));
    body.append(label);
    return input;
  }

  function addJobTitleField(body, onChange, { showRequirement = false } = {}) {
    const select = el('select', { attrs: {
      id: 'pane-job-title', required: '', 'aria-required': 'true', 'aria-describedby': 'pane-job-title-error',
    } });
    const label = el('label', { attrs: { for: select.id }, text: 'Job title' });
    const heading = el('div', { className: 'job-title-heading' }, label);
    if (showRequirement) heading.append(el('small', { attrs: { 'aria-hidden': 'true' }, text: 'Required for ${job_title}' }));
    const error = el('small', { className: 'agent-error', attrs: { id: 'pane-job-title-error', role: 'status' } });
    const field = el('div', { className: 'job-title-field' }, heading, select, error);
    const position = document.createComment('job title field');
    body.append(position);

    let repairing = false;
    function showError(message) {
      error.textContent = message;
      error.hidden = !message;
      if (message && !select.disabled) select.setAttribute('aria-invalid', 'true');
      else select.removeAttribute('aria-invalid');
    }
    function flagInvalid() {
      if (select.disabled || select.value) return;
      showError(repairing ? 'This pane is missing a required job title. Select one to save.' : 'Select a job title.');
      select.focus();
    }
    select.addEventListener('invalid', event => { event.preventDefault(); flagInvalid(); });
    select.addEventListener('blur', event => {
      if (dialog.open && event.relatedTarget?.closest('form') && event.relatedTarget.value !== 'cancel') flagInvalid();
    });
    select.addEventListener('change', () => {
      if (select.value) {
        repairing = false;
        showError('');
      }
      onChange();
    });
    return {
      select,
      flagInvalid,
      get blocked() { return field.isConnected && !select.value; },
      setRecipe(recipe, value, repair = false) {
        const required = recipe?.kind !== 'shell' && recipe?.usesJobTitle === true;
        if (!required) {
          select.replaceChildren();
          select.disabled = true;
          field.remove();
          return;
        }
        const titles = recipe.jobTitles || [];
        const placeholder = new Option(titles.length ? 'Select a job title…' : 'No job titles available', '');
        placeholder.disabled = true;
        select.replaceChildren(placeholder, ...titles.map(title => new Option(title, title)));
        select.value = titles.includes(value) ? value : repair ? '' : titles[0] || '';
        if (!field.isConnected) position.after(field);
        select.disabled = !titles.length;
        repairing = repair && !select.value;
        showError(!titles.length
          ? 'No pane using this template has a job title in this layout yet. Pick another template or add a job_title to a pane entry in this layout.'
          : repairing ? 'This pane is missing a required job title. Select one to save.' : '');
      },
    };
  }

  function submitPaneDialogOnEnter(form, confirm, onBlocked) {
    const listener = event => {
      if (event.key !== 'Enter' || event.isComposing || event.target.tagName === 'BUTTON') return;
      event.preventDefault();
      if (!confirm.disabled) form.requestSubmit(confirm);
      else onBlocked?.();
    };
    form.addEventListener('keydown', listener);
    return () => form.removeEventListener('keydown', listener);
  }

  async function savePaneDraft(form, save) {
    // A late response must never close a newer draft in the shared dialog.
    const focus = document.activeElement;
    const controls = [...form.elements].filter(control => !control.disabled);
    const preventClose = event => event.preventDefault();
    dialog.addEventListener('cancel', preventClose);
    form.setAttribute('aria-busy', 'true');
    for (const control of controls) control.disabled = true;
    try {
      await save();
      closeModal(dialog, 'confirm');
    } finally {
      dialog.removeEventListener('cancel', preventClose);
      form.removeAttribute('aria-busy');
      for (const control of controls) control.disabled = false;
      if (dialog.open && form.contains(focus)) focus.focus();
    }
  }

  function applyUpdatedPane(pane, updated) {
    Object.assign(pane, updated.pane);
    refreshPaneTitle(pane);
    applySavedSettings(updated.settings, workspace().id);
  }

  return { paneDialogField, addAutoStartField, addJobTitleField, submitPaneDialogOnEnter, savePaneDraft, applyUpdatedPane };
}
