import { button, el, recipeBadge, svgIcon } from './dom.js';
import { paneChoiceIndex, paneChoices, suggestPaneName } from './pane-options.js';
import { preferences, validatePreferences } from './settings-preferences.js';
import { formatError } from './transport.js';
import { store, workspace, layoutStyles, workspaceMinimums, terminalFonts, paneName } from './workspace-store.js';

export function createDialogs(dialog, {
  transport, addCatalogPane, applySavedSettings, applyTheme, paneAction, refreshPaneTitle,
  renderPositions, scheduleFit, scheduleSave, showNotice, terminals, updateTabs, writePaneLayout,
}) {
  function confirmAction(title, message, action, {
    destructiveLabel, enterConfirms = false, ignoreComposing = false, decorate,
  } = {}) {
    dialog.querySelector('.dialog-title').textContent = title;
    dialog.querySelector('.dialog-body').textContent = message;
    const confirm = dialog.querySelector('.dialog-actions [value="confirm"]');
    const cancel = dialog.querySelector('.dialog-actions [value="cancel"]');
    const restore = decorate?.(confirm, cancel);
    const onKeydown = event => {
      if (event.key === 'Enter' && !(ignoreComposing && event.isComposing) && !event.repeat && !event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey) {
        event.preventDefault();
        dialog.querySelector('form').requestSubmit(confirm);
      }
    };
    if (enterConfirms) dialog.addEventListener('keydown', onKeydown);
    if (destructiveLabel) {
      confirm.textContent = destructiveLabel;
      confirm.classList.add('destructive-action');
    }
    dialog.returnValue = '';
    dialog.addEventListener('close', async function onClose() {
      dialog.removeEventListener('keydown', onKeydown);
      if (destructiveLabel) {
        confirm.textContent = 'Confirm';
        confirm.classList.remove('destructive-action');
      }
      restore?.();
      if (dialog.returnValue === 'confirm') {
        try { await action(); }
        catch (error) { showNotice(error.message || 'Action failed. Try again. (E_ACTION)'); }
      }
    }, { once: true });
    dialog.showModal();
    if (destructiveLabel) cancel.focus();
  }

  function confirmRestart(pane) {
    confirmAction(`Restart pane “${paneName(pane)}”?`, '', () => paneAction(pane, 'restart'), {
      enterConfirms: true,
      ignoreComposing: true,
      decorate(confirm, cancel) {
        const body = dialog.querySelector('.dialog-body');
        body.hidden = true;
        dialog.classList.add('restart-confirm');
        for (const [control, label, icon] of [[cancel, 'Cancel restart', 'close'], [confirm, 'Restart pane', 'check']]) {
          control.classList.add('icon-button');
          control.setAttribute('aria-label', label);
          control.title = label;
          control.replaceChildren(svgIcon(icon));
        }
        confirm.classList.add('primary-action');
        return () => {
          dialog.classList.remove('restart-confirm');
          body.hidden = false;
          for (const [control, label] of [[cancel, 'Cancel'], [confirm, 'Confirm']]) {
            control.classList.remove('icon-button', 'primary-action');
            control.removeAttribute('aria-label');
            control.removeAttribute('title');
            control.textContent = label;
          }
        };
      },
    });
  }

  function openWorkspaceMinimums() {
    if (!store.state || dialog.open) return;
    const space = workspace();
    const form = dialog.querySelector('form');
    const body = dialog.querySelector('.dialog-body');
    const save = dialog.querySelector('[value="confirm"]');
    form.noValidate = true;
    dialog.returnValue = '';
    body.replaceChildren();
    body.className = 'dialog-body workspace-minimums';
    dialog.querySelector('.dialog-title').textContent = `${space.name} · Minimum pane sizes`;
    save.textContent = 'Save';

    const fields = Object.entries(workspaceMinimums).map(([key, { label, defaultPx, style }]) => {
      const row = document.createElement('div');
      row.className = 'workspace-minimum-row';
      const caption = document.createElement('label');
      caption.htmlFor = key;
      caption.textContent = label;
      const hint = document.createElement('small');
      hint.id = `${key}-hint`;
      hint.textContent = `Default ${defaultPx} px · ${layoutStyles[style][0]} only`;
      caption.append(hint);

      const value = document.createElement('div');
      value.className = 'workspace-minimum-value';
      const input = document.createElement('input');
      input.id = key;
      input.type = 'number';
      input.min = '1';
      input.step = '1';
      input.required = true;
      input.value = space[key] ?? defaultPx;
      input.setAttribute('aria-describedby', hint.id);
      const unit = document.createElement('span');
      unit.textContent = 'px';
      value.append(input, unit);

      const error = document.createElement('div');
      error.id = `${key}-error`;
      error.className = 'workspace-minimum-error';
      error.hidden = true;
      error.setAttribute('role', 'status');
      const validate = () => {
        const pixels = input.valueAsNumber;
        const valid = Number.isSafeInteger(pixels) && pixels > 0;
        error.hidden = valid;
        error.textContent = valid ? '' : 'Enter a positive whole number of pixels.';
        input.setAttribute('aria-invalid', String(!valid));
        input.setAttribute('aria-describedby', valid ? hint.id : `${hint.id} ${error.id}`);
        return valid;
      };
      let resetRequested = false;
      const reset = button(`Reset ${label.toLowerCase()} to ${defaultPx} px`, 'reset', () => {
        input.value = defaultPx;
        resetRequested = true;
        validate();
      });
      input.addEventListener('input', () => {
        resetRequested = false;
        validate();
      });
      row.append(caption, value, reset, error);
      body.append(row);
      return {
        input,
        validate,
        apply() {
          if (resetRequested) delete space[key];
          else if (Object.hasOwn(space, key) || input.valueAsNumber !== defaultPx) space[key] = input.valueAsNumber;
        },
      };
    });

    const validate = event => {
      if (event.submitter?.value !== 'confirm') return;
      const invalid = fields.filter(field => !field.validate());
      if (invalid.length) {
        event.preventDefault();
        invalid[0].input.focus();
      }
    };
    form.addEventListener('submit', validate);
    dialog.addEventListener('close', () => {
      form.noValidate = false;
      form.removeEventListener('submit', validate);
      body.className = 'dialog-body';
      save.textContent = 'Confirm';
      if (dialog.returnValue !== 'confirm' || workspace() !== space) return;
      for (const field of fields) field.apply();
      renderPositions();
      scheduleFit();
      scheduleSave();
    }, { once: true });
    dialog.showModal();
    fields[0].input.focus();
  }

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
      dialog.close('confirm');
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
    name.value = paneName(pane);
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
      if (submitting || title.blocked || confirm.disabled) return;
      submitting = true;
      try {
        const changes = { name: name.value.trim() };
        if (!title.select.disabled) changes.job_title = title.select.value;
        await savePaneDraft(form, () => writePaneLayout(
          revision => transport.updateLayoutPane(pane.id, changes, revision),
          updated => applyUpdatedPane(pane, updated),
        ));
        showNotice('Pane settings updated for this session.');
      } catch (error) {
        submitting = false;
        if (dialog.open) confirm.disabled = title.blocked;
        showNotice(error.message || 'Could not apply pane settings. Try again. (E_PANE_UPDATE)', { kind: 'error' });
      }
    };
    form.addEventListener('submit', submit);
    dialog.returnValue = '';
    dialog.addEventListener('close', () => {
      form.removeEventListener('submit', submit);
      removeEnterListener();
      confirm.textContent = 'Confirm';
      confirm.disabled = false;
      body.className = 'dialog-body';
    }, { once: true });
    dialog.showModal();
    name.focus();
    name.select();
  }

  function shellDialog(targetWorkspace, recipe, editedPane = null) {
    const other = recipe.other === true;
    dialog.querySelector('.dialog-title').textContent = other ? (editedPane ? 'Configure Other pane' : 'Add Other pane') : (editedPane ? 'Configure terminal pane' : 'Add terminal pane');
    const body = dialog.querySelector('.dialog-body');
    body.replaceChildren();
    body.className = 'dialog-body agent-fields';
    const field = (labelText, node) => paneDialogField(body, labelText, node);
    const name = field(other ? 'Name' : 'Pane name', document.createElement('input'));
    name.required = true;
    name.maxLength = 80;
    name.value = editedPane?.title || '';
    const shell = field('Shell', document.createElement('select'));
    shell.required = true;
    if (other) shell.parentElement.hidden = true;
    const shells = other ? [recipe] : paneChoices(store.state).filter(choice => choice.kind === 'shell' && choice.configurable && !choice.other);
    for (const option of shells) shell.add(new Option(option.label, option.id));
    shell.value = recipe.id;
    let nameEdited = Boolean(editedPane);
    const suggestName = () => {
      const label = shell.selectedOptions[0]?.textContent || '';
      name.value = suggestPaneName(store.state.panes, label);
    };
    if (!nameEdited && !other) suggestName();
    name.addEventListener('input', () => { nameEdited = true; });
    shell.addEventListener('change', () => { if (!nameEdited) suggestName(); });
    const cwd = field('Working directory', document.createElement('input'));
    cwd.required = true;
    cwd.value = editedPane?.shellConfig?.cwd || (other ? store.state.currentCwd : store.state.defaultCwd) || '';
    const command = field(other ? 'Startup command (required)' : 'Startup command (optional)', document.createElement('input'));
    command.maxLength = 8192;
    command.required = other;
    command.value = editedPane?.shellConfig?.command || '';
    const autoStart = addAutoStartField(body, editedPane?.shellConfig?.autoStart ?? recipe.autoStart !== false);
    if (other) autoStart.parentElement.hidden = true;
    const adminLabel = document.createElement('label');
    adminLabel.className = 'shell-autostart';
    const elevated = document.createElement('input');
    elevated.type = 'checkbox';
    elevated.checked = editedPane?.shellConfig?.elevated === true;
    adminLabel.append(elevated, document.createTextNode(' Run as administrator '), svgIcon('shield'));
    body.append(adminLabel);
    adminLabel.hidden = other;
    const adminWarning = document.createElement('small');
    adminWarning.className = 'admin-warning';
    adminWarning.textContent = 'Start administrator panes manually. Windows may elevate without asking, depending on UAC settings. Only use this if you trust this TermGrid folder and its controllers.';
    const confirm = dialog.querySelector('[value="confirm"]');
    function updateAdministratorOptions() {
      autoStart.disabled = elevated.checked;
      if (elevated.checked) autoStart.checked = false;
      adminWarning.hidden = other || !elevated.checked;
      confirm.textContent = editedPane ? 'Apply' : autoStart.checked ? 'Create & start' : 'Create';
    }
    elevated.addEventListener('change', updateAdministratorOptions);
    autoStart.addEventListener('change', updateAdministratorOptions);
    updateAdministratorOptions();
    body.append(adminWarning);
    confirm.disabled = !shell.options.length;
    if (editedPane) {
      const hint = document.createElement('small');
      hint.textContent = 'Changes apply when this pane is next started.';
      body.append(hint);
    }
    const form = dialog.querySelector('form');
    const removeEnterListener = submitPaneDialogOnEnter(form, confirm);
    const validate = event => {
      if (event.submitter?.value !== 'confirm') return;
      if (!name.value.trim() || !name.reportValidity() || !cwd.reportValidity() ||
          (other && !command.value.trim()) || !command.reportValidity()) {
        event.preventDefault();
      }
    };
    form.addEventListener('submit', validate);
    dialog.returnValue = '';
    dialog.addEventListener('close', async () => {
      form.removeEventListener('submit', validate);
      removeEnterListener();
      const result = dialog.returnValue;
      confirm.textContent = 'Confirm';
      confirm.disabled = false;
      body.className = 'dialog-body';
      try {
        if (result !== 'confirm') return;
        const options = {
          name: name.value.trim(), template: shell.value, cwd: cwd.value, command: command.value,
          autoStart: autoStart.checked, elevated: !other && elevated.checked,
        };
        if (editedPane) {
          await writePaneLayout(revision => transport.updateLayoutPane(editedPane.id, options, revision), updated => applyUpdatedPane(editedPane, updated));
          showNotice('Updated for this session. Changes take effect the next time this pane starts.');
        } else {
          await addCatalogPane(targetWorkspace, options, options.autoStart);
        }
      } catch (error) { showNotice(error.message || 'Could not add terminal. Try again. (E_PANE_CREATE)'); }
    }, { once: true });
    dialog.showModal();
    name.focus();
    name.select();
  }

  function openNewWorkspace() {
    if (dialog.open) return;
    dialog.querySelector('.dialog-title').textContent = 'New workspace';
    const body = dialog.querySelector('.dialog-body');
    body.replaceChildren();
    body.className = 'dialog-body agent-fields';
    const label = document.createElement('label');
    label.textContent = 'Workspace name';
    const name = document.createElement('input');
    name.setAttribute('aria-label', 'Workspace name');
    name.maxLength = 40;
    name.required = true;
    label.append(name);
    body.append(label);
    const heading = document.createElement('span');
    heading.textContent = 'Choose a pane to start';
    body.append(heading);
    const picker = document.createElement('div');
    picker.className = 'empty-choices';
    const actions = dialog.querySelector('.dialog-actions');
    actions.hidden = true;
    let next = null;
    for (const choice of paneChoices(store.state)) {
      const label = choice.label;
      const card = document.createElement('button');
      card.type = 'button';
      card.className = 'agent-card';
      card.dataset.tooltip = `Add ${label}`;
      card.setAttribute('aria-label', `Add ${label}`);
      card.append(recipeBadge(choice), document.createTextNode(label));
      card.addEventListener('click', () => {
        if (!name.value.trim()) {
          name.setCustomValidity('Enter a workspace name.');
          name.reportValidity();
          return;
        }
        const target = { id: crypto.randomUUID(), name: name.value.trim(), layout: {} };
        const preselected = choice.id;
        next = { preselected, target };
        dialog.close();
      });
      picker.append(card);
    }
    name.addEventListener('input', () => name.setCustomValidity(''));
    picker.addEventListener('keydown', event => {
      if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) return;
      const cards = [...picker.querySelectorAll('button')];
      const index = cards.indexOf(document.activeElement);
      if (index < 0 || !cards.length) return;
      event.preventDefault();
      const step = ['ArrowRight', 'ArrowDown'].includes(event.key) ? 1 : -1;
      cards[(index + step + cards.length) % cards.length].focus();
    });
    name.addEventListener('keydown', event => {
      if (event.key !== 'Enter' || event.isComposing) return;
      event.preventDefault();
      if (!name.value.trim()) {
        name.setCustomValidity('Enter a workspace name.');
        name.reportValidity();
        return;
      }
      picker.querySelector('button')?.focus();
    });
    body.append(picker);
    dialog.addEventListener('close', () => {
      actions.hidden = false;
      body.className = 'dialog-body';
      if (next) openAddPane(next.preselected, next.target);
    }, { once: true });
    dialog.showModal();
    name.focus();
  }

  function paneCard(choice, attrs) {
    return el('button', { className: 'agent-card', attrs: { type: 'button', ...attrs } },
      recipeBadge(choice), choice.label);
  }

  function openAddPane(preselected = null, newWorkspace = null) {
    if (dialog.open || store.paneLayoutPending) return;
    const target = newWorkspace || workspace();
    const choices = paneChoices(store.state);
    const direct = choices.find(choice => choice.id === preselected && choice.kind === 'shell' && choice.configurable);
    if (direct) {
      shellDialog(target, direct);
      return;
    }

    dialog.querySelector('.dialog-title').textContent = 'Add pane';
    dialog.classList.add('add-pane-dialog');
    const body = dialog.querySelector('.dialog-body');
    body.replaceChildren();
    body.className = 'dialog-body agent-fields';
    const workspaceLabel = document.createElement('span');
    workspaceLabel.className = 'agent-workspace';
    workspaceLabel.textContent = target.name;
    const serviceSection = document.createElement('section');
    const serviceHeading = document.createElement('h3');
    serviceHeading.textContent = 'Services';
    const picker = document.createElement('div');
    picker.className = 'agent-picker';
    picker.setAttribute('role', 'radiogroup');
    picker.setAttribute('aria-label', 'Services');
    const shells = choices.filter(choice => choice.kind === 'shell' && choice.configurable);
    const options = choices.filter(choice => !shells.includes(choice));
    let selectedRecipe, jobTitle, edited = false, submitting = false;
    const nameLabel = document.createElement('label');
    nameLabel.textContent = 'Name';
    const name = document.createElement('input');
    name.setAttribute('aria-label', 'Pane name');
    name.required = true;
    name.maxLength = 80;
    name.disabled = true;
    name.placeholder = 'Select a service above...';
    const preview = el('small', { className: 'agent-preview' });
    const error = el('small', { className: 'agent-error', attrs: { role: 'status' } });
    const confirm = dialog.querySelector('[value="confirm"]');
    confirm.textContent = 'Create';
    confirm.disabled = true;
    const existing = new Set(store.state.panes.map(pane => paneName(pane).trim().toLowerCase()));
    function validate() {
      const value = name.value.trim();
      const starts = selectedRecipe.autoStart !== false;
      const description = [selectedRecipe.id, starts ? 'Auto-start' : 'Manual start'];
      if (selectedRecipe.usesPaneName) description.push('Passes pane name');
      if (jobTitle.select.value) description.push(jobTitle.select.value);
      preview.textContent = description.join(' · ');
      confirm.textContent = starts ? 'Create & start' : 'Create';
      const message = !value ? 'Enter a name.' : /[\x00-\x1f]/.test(name.value) ? 'Use a single line for the name.'
        : existing.has(value.toLowerCase()) ? 'That name is unavailable.' : '';
      error.textContent = message;
      confirm.disabled = submitting || Boolean(message) || jobTitle.blocked;
    }
    function select(index, focus = false) {
      selectedRecipe = options[index];
      jobTitle.setRecipe(selectedRecipe, jobTitle.select.value);
      name.disabled = false;
      [...picker.children].forEach((card, i) => {
        card.setAttribute('aria-checked', String(i === index));
        card.tabIndex = i === index ? 0 : -1;
      });
      if (!edited) name.value = suggestPaneName(store.state.panes, selectedRecipe.label);
      validate();
      if (focus) picker.children[index].focus();
    }
    options.forEach((choice, index) => {
      const card = paneCard(choice, {
        role: 'radio',
        'aria-checked': 'false',
        tabindex: index === 0 ? 0 : -1,
        'aria-label': choice.label,
        'data-tooltip': 'Create a ' + choice.label + ' pane',
      });
      card.addEventListener('click', () => select(index));
      card.addEventListener('keydown', event => {
        if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) return;
        event.preventDefault();
        const step = ['ArrowRight', 'ArrowDown'].includes(event.key) ? 1 : -1;
        select((index + step + options.length) % options.length, true);
      });
      picker.append(card);
    });
    const shellPicker = el('div', { className: 'shell-picker' });
    let shellChoice;
    for (const choice of shells) {
      const card = paneCard(choice, {
        'aria-label': 'Create ' + choice.label + ' pane',
        'data-tooltip': choice.other ? 'Start a custom command' : 'Start a new ' + choice.label + ' session',
      });
      card.addEventListener('click', () => {
        shellChoice = choice;
        dialog.close('shell');
      });
      shellPicker.append(card);
    }
    body.append(workspaceLabel);
    if (options.length) {
      serviceSection.append(serviceHeading, picker);
      body.append(serviceSection);
    }
    if (shells.length) {
      body.append(el('section', { className: 'shell-section' }, el('h3', { text: 'Shells & Custom' }), shellPicker));
    }
    const form = dialog.querySelector('form');
    const removeEnterListener = submitPaneDialogOnEnter(form, confirm, () => jobTitle?.flagInvalid());
    name.addEventListener('input', () => {
      edited = true;
      validate();
    });
    if (options.length) {
      nameLabel.append(name);
      body.append(nameLabel);
      jobTitle = addJobTitleField(body, validate, { showRequirement: true });
      jobTitle.setRecipe(null);
      body.append(preview, error);
      const initial = paneChoiceIndex(options, preselected);
      if (initial !== -1) select(initial);
    } else confirm.hidden = true;
    if (!choices.length) {
      const unavailable = document.createElement('p');
      unavailable.textContent = 'No pane recipes are available in this layout.';
      body.append(unavailable);
    }
    const submit = async event => {
      if (event.submitter?.value !== 'confirm') return;
      event.preventDefault();
      if (!selectedRecipe || submitting || jobTitle.blocked || confirm.disabled) return;
      submitting = true;
      const options = { template: selectedRecipe.id, name: name.value.trim() };
      if (!jobTitle.select.disabled) options.job_title = jobTitle.select.value;
      try {
        await savePaneDraft(form, () => addCatalogPane(target, options, selectedRecipe.autoStart !== false));
      } catch (error) {
        submitting = false;
        if (dialog.open) validate();
        showNotice(error.message || 'Could not add pane. Try again. (E_PANE_CREATE)', { kind: 'error' });
      }
    };
    form.addEventListener('submit', submit);
    dialog.returnValue = '';
    dialog.addEventListener('close', () => {
      form.removeEventListener('submit', submit);
      removeEnterListener();
      const result = dialog.returnValue;
      confirm.textContent = 'Confirm';
      confirm.disabled = false;
      confirm.hidden = false;
      body.className = 'dialog-body';
      dialog.classList.remove('add-pane-dialog');
      if (result === 'shell') shellDialog(target, shellChoice);
    }, { once: true });
    dialog.showModal();
    if (preselected === null) shellPicker.firstElementChild?.focus();
  }

  function openSettings() {
    dialog.querySelector('.dialog-title').textContent = 'Settings';
    dialog.querySelector('.dialog-title').prepend(svgIcon('settings'));
    const body = dialog.querySelector('.dialog-body');
    body.replaceChildren();
    body.classList.add('settings-fields');
    dialog.classList.add('settings-dialog');
    const target = workspace();
    let selectedTheme = store.state.settings.theme || 'system';
    const close = button('Close settings', 'close', () => dialog.close('cancel'));
    close.classList.add('settings-close');
    dialog.querySelector('.dialog-title').after(close);
    const form = dialog.querySelector('form');
    form.noValidate = true;
    const save = form.querySelector('[value="confirm"]');
    save.textContent = 'Apply';
    save.classList.add('settings-save');
    body.innerHTML = `
      <div class="settings-tabs" role="tablist" aria-label="Settings sections"></div>
      <section class="settings-section" data-section="appearance" role="tabpanel" aria-label="Appearance">
        <div class="settings-section-head"><strong>Appearance</strong><small>This session</small></div>
        <div class="settings-row"><div><strong>Theme</strong><small>System, Day, or Night mode</small></div><div class="settings-themes" role="group" aria-label="Theme"></div></div>
        <div class="settings-row"><label for="settings-palette"><strong>Terminal palette</strong></label><select id="settings-palette" aria-label="Terminal palette"><option value="dark-slate">Dark slate</option><option value="match-app">Match app</option><option value="high-contrast">High contrast</option><option value="light">Light</option></select></div>
        <div class="settings-font-row"><label for="settings-family"><strong>Font family</strong><select id="settings-family" aria-label="Terminal font family"></select></label>
          <div><label for="settings-font"><strong>Font size</strong></label><div class="settings-stepper"><button type="button" data-adjust="-1" aria-label="Decrease font size" data-tooltip="Decrease font size">−</button><span><input id="settings-font" aria-label="Terminal font size" type="number" min="10" max="32" step="1" required> px</span><button type="button" data-adjust="1" aria-label="Increase font size" data-tooltip="Increase font size">+</button></div></div></div>
        <div class="settings-preview" aria-live="polite"></div>
        <div class="settings-row"><strong>Cursor style</strong><div class="settings-cursors" role="group" aria-label="Cursor style"></div></div>
        <div class="settings-row"><label for="settings-blink"><strong>Cursor blink</strong></label><label class="settings-switch"><input id="settings-blink" type="checkbox" role="switch" aria-label="Cursor blink"><span aria-hidden="true"></span></label></div>
      </section>
      <section class="settings-section" data-section="terminal" role="tabpanel" aria-label="Terminal" hidden>
        <div class="settings-section-head"><strong>Terminal</strong><small>This session</small></div>
        <div class="settings-row settings-scroll-row"><div><label for="settings-scrollback"><strong>Scrollback</strong></label><small>Lines kept per terminal</small></div><div class="settings-scroll-controls"><div class="settings-presets" role="group" aria-label="Scrollback presets"></div><button type="button" class="settings-custom" aria-controls="settings-scrollback" data-tooltip="Enter a custom scrollback value">Custom…</button><input id="settings-scrollback" aria-label="Terminal scrollback" type="number" min="100" max="100000" step="1" required></div></div>
        <div class="settings-row"><div><label for="settings-copy"><strong>Copy on selection</strong></label><small>Automatically copy highlighted terminal text</small></div><label class="settings-switch"><input id="settings-copy" type="checkbox" role="switch" aria-label="Copy on selection"><span aria-hidden="true"></span></label></div>
        <div class="settings-row"><div><label for="settings-paste-guard"><strong>Multi-line paste guard</strong></label><small>Confirm before pasting multiple lines</small></div><label class="settings-switch"><input id="settings-paste-guard" type="checkbox" role="switch" aria-label="Multi-line paste guard"><span aria-hidden="true"></span></label></div>
        <div class="settings-row"><label for="settings-right-click"><strong>Right-click</strong></label><select id="settings-right-click" aria-label="Right-click"><option value="menu">Menu</option><option value="paste">Paste</option></select></div>
      </section>
      <section class="settings-section" data-section="behavior" role="tabpanel" aria-label="Behavior" hidden>
        <div class="settings-section-head"><strong>Behavior</strong><small>This session</small></div>
        <div class="settings-row"><div><label for="settings-exit"><strong>Confirm before closing</strong></label><small>Prompt when any pane is open</small></div><label class="settings-switch"><input id="settings-exit" type="checkbox" role="switch" aria-label="Confirm before closing"><span aria-hidden="true"></span></label></div>
        <div class="settings-row"><strong>Attention alert</strong><div class="settings-alerts" role="group" aria-label="Attention alert"></div></div>
      </section>
      <section class="settings-section" data-section="shortcuts" role="tabpanel" aria-label="Shortcuts" hidden>
        <div class="settings-section-head"><strong>Shortcuts</strong></div>
        <dl class="settings-shortcuts"><dt><kbd>Alt</kbd> + <kbd>Shift</kbd> + <kbd>R</kbd></dt><dd>Retile panes in Auto-retile</dd><dt><kbd>Alt</kbd> + <kbd>Arrow</kbd></dt><dd>Move focused pane in Auto-retile or swap along the layout axis in Columns or Rows</dd><dt><kbd>Alt</kbd> + <kbd>Shift</kbd> + <kbd>Arrow</kbd></dt><dd>Resize focused pane in Auto-retile</dd><dt><kbd>F</kbd></dt><dd>Maximize or restore focused pane</dd><dt><kbd>Esc</kbd></dt><dd>Close dialog or restore maximized pane</dd></dl>
      </section>
      <div class="settings-utility-status" role="status" aria-live="polite"></div>
      <div class="settings-reset-confirm" hidden><span>Reset all settings to defaults?</span><button type="button" class="settings-reset-cancel">Cancel</button><button type="button" class="settings-reset-accept">Reset</button></div>
      `;
    const actions = dialog.querySelector('.dialog-actions');
    const utilities = document.createElement('div');
    utilities.className = 'settings-utilities';
    const file = document.createElement('input');
    file.type = 'file';
    file.accept = '.json,application/json';
    file.hidden = true;
    body.append(file);
    const utilityStatus = body.querySelector('.settings-utility-status');
    const resetConfirm = body.querySelector('.settings-reset-confirm');
    let settingsActive = true;
    const reset = button('Reset to defaults', 'reset', () => {
      resetConfirm.hidden = false;
      body.querySelector('.settings-reset-cancel').focus();
    });
    const exportButton = button('Export settings', 'export', () => {
      const data = { version: 1, preferences: preferences({ ...store.state.settingsDefaults, ...store.state.settings }) };
      const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }));
      const link = document.createElement('a');
      link.href = url;
      link.download = 'termgrid-settings.json';
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
    const importButton = button('Import settings', 'import', () => file.click());
    utilities.append(reset, exportButton, importButton);
    actions.prepend(utilities);
    function applyPreferences(values) {
      Object.assign(store.state.settings, values);
      for (const entry of terminals.values()) { entry.term.options.scrollback = store.state.settings.scrollback || 5000; }
      applyTheme(store.state.settings.theme || 'system');
      scheduleSave();
      updateTabs();
      scheduleFit();
      dialog.close('cancel');
    }
    body.querySelector('.settings-reset-cancel').addEventListener('click', () => {
      resetConfirm.hidden = true;
      reset.focus();
    });
    body.querySelector('.settings-reset-accept').addEventListener('click', () => {
      try { applyPreferences(validatePreferences({ version: 1, preferences: preferences(store.state.settingsDefaults || {}) })); }
      catch (error) { utilityStatus.textContent = formatError(error.message); }
    });
    file.addEventListener('change', async () => {
      const importedFile = file.files[0];
      if (!importedFile) return;
      try {
        if (importedFile.size > 65536) throw new Error('Settings file is too large.');
        const values = validatePreferences(JSON.parse(await importedFile.text()));
        if (!settingsActive) return;
        applyPreferences(values);
      } catch (error) {
        utilityStatus.textContent = error instanceof SyntaxError ? 'Settings file is not valid JSON.' : formatError(error.message);
      }
      finally { file.value = ''; }
    });
    const tabs = body.querySelector('.settings-tabs');
    const sections = [...body.querySelectorAll('[data-section]')];
    function selectSection(index, focus = false) {
      sections.forEach((section, i) => { section.hidden = i !== index; });
      [...tabs.children].forEach((tab, i) => {
        tab.setAttribute('aria-selected', String(i === index));
        tab.tabIndex = i === index ? 0 : -1;
      });
      if (focus) tabs.children[index].focus();
    }
    for (const [index, [label, icon]] of [['Appearance', 'theme'], ['Terminal', 'terminal'], ['Behavior', 'behavior'], ['Shortcuts', 'keyboard']].entries()) {
      const tab = document.createElement('button');
      tab.type = 'button';
      tab.setAttribute('role', 'tab');
      tab.setAttribute('aria-label', label);
      tab.dataset.tooltip = label;
      tab.append(svgIcon(icon));
      tab.addEventListener('click', () => selectSection(index));
      tab.addEventListener('keydown', event => { if (['ArrowLeft', 'ArrowRight'].includes(event.key)) {
        event.preventDefault();
        selectSection((index + (event.key === 'ArrowRight' ? 1 : -1) + sections.length) % sections.length, true);
      } });
      tabs.append(tab);
    }
    selectSection(0);
    const font = body.querySelector('#settings-font');
    font.value = store.state.settings.fontSize || 14;
    const family = body.querySelector('#settings-family');
    for (const value of terminalFonts) family.add(new Option(value, value));
    family.value = terminalFonts.includes(store.state.settings.fontFamily) ? store.state.settings.fontFamily : 'Consolas';
    const palette = body.querySelector('#settings-palette');
    palette.value = ['dark-slate', 'match-app', 'high-contrast', 'light'].includes(store.state.settings.terminalPalette) ? store.state.settings.terminalPalette : 'dark-slate';
    const blink = body.querySelector('#settings-blink');
    blink.checked = store.state.settings.cursorBlink !== false;
    let cursorStyle = ['block', 'bar', 'underline'].includes(store.state.settings.cursorStyle) ? store.state.settings.cursorStyle : 'block';
    const cursors = body.querySelector('.settings-cursors');
    for (const [value, glyph] of [['block', '▮'], ['bar', '│'], ['underline', '▁']]) {
      const control = document.createElement('button');
      control.type = 'button';
      control.textContent = glyph;
      control.setAttribute('aria-label', `${value} cursor`);
      control.dataset.tooltip = `${value} cursor`;
      control.addEventListener('click', () => {
        cursorStyle = value;
        updateCursors();
      });
      cursors.append(control);
    }
    function updateCursors() { [...cursors.children].forEach((control, i) => control.setAttribute('aria-pressed', String(['block', 'bar', 'underline'][i] === cursorStyle))); }
    updateCursors();
    const scrollback = body.querySelector('#settings-scrollback');
    scrollback.value = store.state.settings.scrollback || 5000;
    const copyOnSelection = body.querySelector('#settings-copy');
    copyOnSelection.checked = store.state.settings.copyOnSelection === true;
    const pasteGuard = body.querySelector('#settings-paste-guard');
    pasteGuard.checked = store.state.settings.multilinePasteGuard === true;
    const rightClick = body.querySelector('#settings-right-click');
    rightClick.value = store.state.settings.rightClick === 'paste' ? 'paste' : 'menu';
    let attention = ['mute', 'visual', 'bell'].includes(store.state.settings.attentionAlert) ? store.state.settings.attentionAlert : 'mute';
    const alerts = body.querySelector('.settings-alerts');
    for (const value of ['mute', 'visual', 'bell']) {
      const control = document.createElement('button');
      control.type = 'button';
      control.append(svgIcon(value));
      control.setAttribute('aria-label', `${value} attention alert`);
      control.dataset.tooltip = `${value} attention alert`;
      control.addEventListener('click', () => {
        attention = value;
        updateAlerts();
      });
      alerts.append(control);
    }
    function updateAlerts() { [...alerts.children].forEach((control, i) => control.setAttribute('aria-pressed', String(['mute', 'visual', 'bell'][i] === attention))); }
    updateAlerts();
    const exitConfirm = body.querySelector('#settings-exit');
    exitConfirm.checked = store.state.settings.confirmExit !== false;
    const preview = body.querySelector('.settings-preview');
    const examplePane = store.state.panes.find(pane => target?.layout?.[pane.id]);
    function updatePreview() {
      preview.textContent = `› ${examplePane ? paneName(examplePane) : 'Terminal'} — ready (${font.value || '–'}px preview)`;
      preview.style.fontSize = `${Math.max(10, Math.min(32, Number(font.value) || 14))}px`;
      preview.style.fontFamily = `${family.value}, monospace`;
    }
    font.addEventListener('input', updatePreview);
    family.addEventListener('change', updatePreview);
    updatePreview();
    for (const step of body.querySelectorAll('[data-adjust]')) step.addEventListener('click', () => {
      const next = Math.max(10, Math.min(32, (Number(font.value) || 14) + Number(step.dataset.adjust)));
      font.value = next;
      updatePreview();
    });
    const themes = body.querySelector('.settings-themes');
    for (const [mode, icon, label] of [['system', '◐', 'System'], ['light', '☀', 'Day'], ['dark', '☾', 'Night']]) {
      const control = document.createElement('button');
      control.type = 'button';
      control.textContent = icon;
      control.setAttribute('aria-label', `${label} theme`);
      control.dataset.tooltip = `${label} theme`;
      control.addEventListener('click', () => {
        selectedTheme = mode;
        updateThemes();
      });
      themes.append(control);
    }
    function updateThemes() { [...themes.children].forEach((control, i) => control.setAttribute('aria-pressed', String(['system', 'light', 'dark'][i] === selectedTheme))); }
    updateThemes();
    const presets = body.querySelector('.settings-presets');
    const scrollbackPresets = [2000, 5000, 10000, 25000];
    const custom = body.querySelector('.settings-custom');
    function showCustom(show) {
      scrollback.hidden = !show;
      custom.setAttribute('aria-expanded', String(show));
    }
    custom.addEventListener('click', () => {
      showCustom(true);
      scrollback.focus();
      scrollback.select();
    });
    for (const value of scrollbackPresets) {
      const chip = document.createElement('button');
      chip.type = 'button';
      chip.textContent = `${value / 1000}k`;
      chip.setAttribute('aria-label', `${value} lines of scrollback`);
      chip.dataset.tooltip = `${value} lines of scrollback`;
      chip.addEventListener('click', () => {
        scrollback.value = value;
        showCustom(false);
        updatePresets();
      });
      presets.append(chip);
    }
    function updatePresets() { [...presets.children].forEach((chip, i) => chip.setAttribute('aria-pressed', String(Number(scrollback.value) === scrollbackPresets[i]))); }
    scrollback.addEventListener('input', updatePresets);
    showCustom(!scrollbackPresets.includes(Number(scrollback.value)));
    updatePresets();
    dialog.returnValue = '';
    const validate = event => {
      if (event.submitter?.value === 'confirm') {
        if (!font.checkValidity()) {
          selectSection(0);
          font.reportValidity();
          event.preventDefault();
        }
        else if (!scrollback.checkValidity()) {
          selectSection(1);
          showCustom(true);
          scrollback.reportValidity();
          event.preventDefault();
        }
      }
    };
    form.addEventListener('submit', validate);
    dialog.addEventListener('close', () => {
      settingsActive = false;
      form.removeEventListener('submit', validate);
      form.noValidate = false;
      body.classList.remove('settings-fields');
      dialog.classList.remove('settings-dialog');
      close.remove();
      utilities.remove();
      save.textContent = 'Confirm';
      save.classList.remove('settings-save');
      if (dialog.returnValue !== 'confirm') return;
      store.state.settings.fontSize = Number(font.value);
      store.state.settings.scrollback = Number(scrollback.value);
      store.state.settings.fontFamily = family.value;
      store.state.settings.terminalPalette = palette.value;
      store.state.settings.cursorStyle = cursorStyle;
      store.state.settings.cursorBlink = blink.checked;
      store.state.settings.confirmExit = exitConfirm.checked;
      store.state.settings.copyOnSelection = copyOnSelection.checked;
      store.state.settings.multilinePasteGuard = pasteGuard.checked;
      store.state.settings.rightClick = rightClick.value;
      store.state.settings.attentionAlert = attention;
      for (const entry of terminals.values()) entry.term.options.scrollback = store.state.settings.scrollback;
      applyTheme(selectedTheme);
      scheduleSave();
      updateTabs();
      scheduleFit();
    }, { once: true });
    dialog.showModal();
  }

  return { confirmAction, confirmRestart, openWorkspaceMinimums, paneSettingsDialog, shellDialog, openNewWorkspace, openAddPane, openSettings };
}
