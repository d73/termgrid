import { button } from '../dom.js';
import { store, workspace, layoutStyles, workspaceMinimums } from '../workspace-store.js';
import { showModal } from './modal.js';

export function createOpenWorkspaceMinimums(dialog, { renderPositions, scheduleFit, scheduleSave }) {
  function openWorkspaceMinimums() {
    if (!store.state || dialog.open) return;
    const space = workspace();
    const form = dialog.querySelector('form');
    const body = dialog.querySelector('.dialog-body');
    const save = dialog.querySelector('[value="confirm"]');
    form.noValidate = true;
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
    showModal(dialog, result => {
      form.removeEventListener('submit', validate);
      if (result !== 'confirm' || workspace() !== space) return;
      for (const field of fields) field.apply();
      renderPositions();
      scheduleFit();
      scheduleSave();
    }, fields[0].input);
  }

  return openWorkspaceMinimums;
}
