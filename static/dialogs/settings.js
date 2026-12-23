import { button, svgIcon } from '../dom.js';
import { preferences, restorePreferences, validatePreferences } from '../settings-preferences.js';
import { formatError } from '../transport.js';
import { store, workspace, terminalFonts, paneName } from '../workspace-store.js';
import { showModal, closeModal } from './modal.js';

function choiceGroup(container, choices, initial) {
  let selected = choices.some(([value]) => value === initial) ? initial : choices[0][0];
  const buttons = new Map();
  function select(value) {
    selected = value;
    for (const [key, button] of buttons) button.setAttribute('aria-pressed', String(key === value));
  }
  for (const [value, content, label] of choices) {
    const control = document.createElement('button');
    control.type = 'button';
    control.append(content);
    control.setAttribute('aria-label', label);
    control.dataset.tooltip = label;
    control.addEventListener('click', () => select(value));
    buttons.set(value, control);
    container.append(control);
  }
  select(selected);
  return () => selected;
}

export function createOpenSettings(dialog, { transport, applyTheme, scheduleFit, scheduleSave, terminals, updateTabs }) {
  function openSettings() {
    dialog.querySelector('.dialog-title').textContent = 'Settings';
    dialog.querySelector('.dialog-title').prepend(svgIcon('settings'));
    const body = dialog.querySelector('.dialog-body');
    body.replaceChildren();
    body.classList.add('settings-fields');
    dialog.classList.add('settings-dialog');
    const target = workspace();
    const close = button('Close settings', 'close', () => closeModal(dialog, 'cancel'));
    close.classList.add('settings-close');
    dialog.querySelector('.dialog-title').after(close);
    const form = dialog.querySelector('form');
    form.noValidate = true;
    const save = form.querySelector('[value="confirm"]');
    save.textContent = dialog.dataset.inline ? 'Done' : 'Apply';
    if (dialog.dataset.inline) form.querySelector('[value="cancel"]').hidden = true;
    save.classList.add('settings-save');
    body.innerHTML = `
      <div class="settings-tabs" role="tablist" aria-label="Settings sections"></div>
      <section class="settings-section" data-section="appearance" role="tabpanel" aria-label="Appearance">
        <div class="settings-section-head"><strong>Appearance</strong><small>All workspaces</small></div>
        <div class="settings-row"><div><strong>Theme</strong><small>System, Day, or Night mode</small></div><div class="settings-themes" role="group" aria-label="Theme"></div></div>
        <div class="settings-row"><label for="settings-palette"><strong>Terminal palette</strong></label><select id="settings-palette" aria-label="Terminal palette"><option value="dark-slate">Dark slate</option><option value="match-app">Match app</option><option value="high-contrast">High contrast</option><option value="light">Light</option></select></div>
        <div class="settings-font-row"><label for="settings-family"><strong>Font family</strong><select id="settings-family" aria-label="Terminal font family"></select></label>
          <div><label for="settings-font"><strong>Font size</strong></label><div class="settings-stepper"><button type="button" data-adjust="-1" aria-label="Decrease font size" data-tooltip="Decrease font size">−</button><span><input id="settings-font" aria-label="Terminal font size" type="number" min="10" max="32" step="1" required> px</span><button type="button" data-adjust="1" aria-label="Increase font size" data-tooltip="Increase font size">+</button></div></div></div>
        <div class="settings-preview" aria-live="polite"></div>
        <div class="settings-row"><strong>Cursor style</strong><div class="settings-cursors" role="group" aria-label="Cursor style"></div></div>
        <div class="settings-row"><label for="settings-blink"><strong>Cursor blink</strong></label><label class="settings-switch"><input id="settings-blink" type="checkbox" role="switch" aria-label="Cursor blink"><span aria-hidden="true"></span></label></div>
      </section>
      <section class="settings-section" data-section="terminal" role="tabpanel" aria-label="Terminal" hidden>
        <div class="settings-section-head"><strong>Terminal</strong><small>All workspaces</small></div>
        <div class="settings-row settings-scroll-row"><div><label for="settings-scrollback"><strong>Scrollback</strong></label><small>Lines kept per terminal</small></div><div class="settings-scroll-controls"><div class="settings-presets" role="group" aria-label="Scrollback presets"></div><button type="button" class="settings-custom" aria-controls="settings-scrollback" data-tooltip="Enter a custom scrollback value">Custom…</button><input id="settings-scrollback" aria-label="Terminal scrollback" type="number" min="100" max="100000" step="1" required></div></div>
        <div class="settings-row"><div><label for="settings-copy"><strong>Copy on selection</strong></label><small>Automatically copy highlighted terminal text</small></div><label class="settings-switch"><input id="settings-copy" type="checkbox" role="switch" aria-label="Copy on selection"><span aria-hidden="true"></span></label></div>
        <div class="settings-row"><div><label for="settings-paste-guard"><strong>Multi-line paste guard</strong></label><small>Confirm before pasting multiple lines</small></div><label class="settings-switch"><input id="settings-paste-guard" type="checkbox" role="switch" aria-label="Multi-line paste guard"><span aria-hidden="true"></span></label></div>
        <div class="settings-row"><label for="settings-right-click"><strong>Right-click</strong></label><select id="settings-right-click" aria-label="Right-click"><option value="menu">Menu</option><option value="paste">Paste</option></select></div>
      </section>
      <section class="settings-section" data-section="behavior" role="tabpanel" aria-label="Behavior" hidden>
        <div class="settings-section-head"><strong>Behavior</strong><small>All workspaces</small></div>
        <div class="settings-row"><div><label for="settings-brake"><strong>Show emergency stop button</strong></label><small>Esc ×5 still works when hidden</small></div><label class="settings-switch"><input id="settings-brake" type="checkbox" role="switch" aria-label="Show emergency stop button"><span aria-hidden="true"></span></label></div>
        <div class="settings-row"><div><label for="settings-exit"><strong>Confirm before closing</strong></label><small>Prompt when any pane is open</small></div><label class="settings-switch"><input id="settings-exit" type="checkbox" role="switch" aria-label="Confirm before closing"><span aria-hidden="true"></span></label></div>
        <div class="settings-row"><strong>Attention alert</strong><div class="settings-alerts" role="group" aria-label="Attention alert"></div></div>
        <div class="settings-row"><div><strong>While agent is working</strong><small>Primary Ctrl+Enter action on steer-capable panes</small></div><div class="settings-turn-action" role="group" aria-label="While agent is working"></div></div>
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
    if (transport && store.state.managedTeam) {
      const team = store.state.managedTeam;
      const request = (action, confirm) => transport.request('/api/teams/current-action', {
        method: 'POST', body: JSON.stringify({ team, action, confirm }),
      });
      async function run(action) {
        const controls = [...utilities.querySelectorAll('button')];
        controls.forEach(control => control.disabled = true);
        utilityStatus.textContent = '';
        try {
          let revision;
          if (action !== 'reload') {
            const review = await request(action);
            const verb = action === 'restart' ? 'Restart' : 'Shut down';
            if (!dialog.isConnected || !window.confirm(verb + ' TermGrid and aiChat for ' + team +
                '? Active pane sessions will end and unsaved work may be lost.')) return;
            revision = review.revision;
          }
          utilityStatus.textContent = 'Waiting for ' + team + '…';
          await request(action, revision);
          utilityStatus.textContent = action === 'shutdown' ? 'Shutdown requested.' :
            action === 'restart' ? 'Restarting servers…' : 'Reloading windows…';
        } catch (error) {
          utilityStatus.textContent = formatError(error.message);
        } finally {
          controls.forEach(control => control.disabled = false);
        }
      }
      utilities.append(
        button('Reload Windows', 'reloadWindows', () => run('reload')),
        button('Restart Servers', 'restart', () => run('restart')),
        button('Shutdown', 'power', () => run('shutdown'), true),
      );
    }
    actions.prepend(utilities);
    function applyPreferences(values) {
      Object.assign(store.state.settings, values);
      restorePreferences(store.state.settings);
      terminals.setScrollback(store.state.settings.scrollback || 5000);
      applyTheme(store.state.settings.theme || 'system');
      scheduleSave();
      if (!dialog.dataset.inline) updateTabs();
      scheduleFit();
      closeModal(dialog, 'cancel');
    }
    body.querySelector('.settings-reset-cancel').addEventListener('click', () => {
      resetConfirm.hidden = true;
      reset.focus();
    });
    body.querySelector('.settings-reset-accept').addEventListener('click', () => {
      try { applyPreferences(validatePreferences({ version: 1, preferences: preferences({ showEmergencyStop: true, suitePreferences: {landing:'terminal',volume:'100',type:'0',size:'4',provider:''}, managedTurnAction: 'queue', ...store.state.settingsDefaults }) })); }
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
    for (const [index, [label, icon]] of [['Appearance', 'theme'], ['Terminal', 'terminal'], ['Behavior', 'behavior']].entries()) {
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
    if (dialog.dataset.inline) {
      tabs.remove();
      sections[0].hidden = true;
      for (const section of sections.slice(1)) {
        section.hidden = false;
        section.removeAttribute('role');
      }
    } else selectSection(0);
    const font = body.querySelector('#settings-font');
    font.value = store.state.settings.fontSize || 14;
    const family = body.querySelector('#settings-family');
    for (const value of terminalFonts) family.add(new Option(value, value));
    family.value = terminalFonts.includes(store.state.settings.fontFamily) ? store.state.settings.fontFamily : 'Consolas';
    const palette = body.querySelector('#settings-palette');
    palette.value = ['dark-slate', 'match-app', 'high-contrast', 'light'].includes(store.state.settings.terminalPalette) ? store.state.settings.terminalPalette : 'dark-slate';
    const blink = body.querySelector('#settings-blink');
    blink.checked = store.state.settings.cursorBlink !== false;
    const cursorStyle = choiceGroup(body.querySelector('.settings-cursors'), [
      ['block', '▮', 'block cursor'], ['bar', '│', 'bar cursor'], ['underline', '▁', 'underline cursor'],
    ], store.state.settings.cursorStyle);
    const scrollback = body.querySelector('#settings-scrollback');
    scrollback.value = store.state.settings.scrollback || 5000;
    const copyOnSelection = body.querySelector('#settings-copy');
    copyOnSelection.checked = store.state.settings.copyOnSelection === true;
    const pasteGuard = body.querySelector('#settings-paste-guard');
    pasteGuard.checked = store.state.settings.multilinePasteGuard === true;
    const rightClick = body.querySelector('#settings-right-click');
    rightClick.value = store.state.settings.rightClick === 'paste' ? 'paste' : 'menu';
    const attention = choiceGroup(body.querySelector('.settings-alerts'),
      ['mute', 'visual', 'bell'].map(value => [value, svgIcon(value), `${value} attention alert`]),
      store.state.settings.attentionAlert);
    const managedTurnAction = choiceGroup(body.querySelector('.settings-turn-action'), [
      ['queue', 'Queue', 'Queue'], ['steer', 'Steer', 'Steer'],
    ], store.state.settings.managedTurnAction);
    const exitConfirm = body.querySelector('#settings-exit');
    const brake = body.querySelector('#settings-brake');
    brake.checked = localStorage.getItem('showEmergencyStop') !== 'off';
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
    const selectedTheme = choiceGroup(body.querySelector('.settings-themes'), [
      ['system', '◐', 'System theme'], ['light', '☀', 'Day theme'], ['dark', '☾', 'Night theme'],
    ], store.state.settings.theme);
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
    const validate = event => {
      if (event.submitter?.value === 'confirm') {
        if (!dialog.dataset.inline && !font.checkValidity()) {
          selectSection(0);
          font.reportValidity();
          event.preventDefault();
        }
        else if (!scrollback.checkValidity()) {
          if (!dialog.dataset.inline) selectSection(1);
          showCustom(true);
          scrollback.reportValidity();
          event.preventDefault();
        }
      }
    };
    form.addEventListener('submit', validate);
    function commit() {
      if (!dialog.dataset.inline) {
        if (font.checkValidity()) store.state.settings.fontSize = Number(font.value);
        store.state.settings.fontFamily = family.value;
        store.state.settings.terminalPalette = palette.value;
        store.state.settings.cursorStyle = cursorStyle();
        store.state.settings.cursorBlink = blink.checked;
      }
      if (scrollback.checkValidity()) store.state.settings.scrollback = Number(scrollback.value);
      store.state.settings.confirmExit = exitConfirm.checked;
      store.state.settings.showEmergencyStop = brake.checked;
      localStorage.setItem('showEmergencyStop', brake.checked ? 'on' : 'off');
      window.dispatchEvent(new Event('brake-preference'));
      store.state.settings.copyOnSelection = copyOnSelection.checked;
      store.state.settings.multilinePasteGuard = pasteGuard.checked;
      store.state.settings.rightClick = rightClick.value;
      store.state.settings.attentionAlert = attention();
      store.state.settings.managedTurnAction = managedTurnAction();
      terminals.setScrollback(store.state.settings.scrollback);
      // Refresh managed-pane actions without restoring the detached Appearance controls.
      applyTheme(dialog.dataset.inline ? store.state.settings.theme || 'system' : selectedTheme());
      scheduleSave();
      if (!dialog.dataset.inline) updateTabs();
      scheduleFit();
    }
    if (dialog.dataset.inline) {
      body.addEventListener('change', event => {
        if (event.target.matches('select[id^=settings-],input[id^=settings-]')) commit();
      });
      body.addEventListener('click', event => {
        if (event.target.closest('[aria-pressed], [data-adjust]')) commit();
      });
    }
    if (dialog.dataset.inline) sections[0].remove();
    showModal(dialog, result => {
      settingsActive = false;
      form.removeEventListener('submit', validate);
      close.remove();
      utilities.remove();
      if (result === 'confirm' && !dialog.dataset.inline) commit();
    });
  }

  return openSettings;
}
