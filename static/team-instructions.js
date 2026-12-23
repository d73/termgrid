import {available,preferred,newSettings,selectors,summary,validModel} from './team-choices.js';
import { instructionTree } from './team-instruction-tree.js';
import { button, esc, option, providers } from './team-ui.js';
import { agreements, responsibilities, hierarchy, AGREEMENT_TAB } from './team-model.js';

export function draftSection(state, { dialog, render, request, transport }) {
  const { rows, tab, template, agreement, detected } = state;
  const { manager, node } = hierarchy(state);
  function reportingLine(i) {
    const parent = manager(i);
    if (parent >= -1) return { reportsTo: node(parent)?.name ?? 'You' };
    return { group: node(parent).name, reportsTo: node(manager(parent))?.name ?? 'You' };
  }
  const panel = document.createElement('dialog');
  panel.className = 'writing';
  const section = rows[tab]?.name ?? null;
  const saved = state.editingName && state.directory.teams[state.editingName];
  const current = section === null ? agreement : responsibilities(state, tab);
  const controller = new AbortController();
  panel.innerHTML = `<h2>Draft · ${esc(section ?? 'Team agreement')}</h2>
      <p>Review the prompt before sending. ${saved ? 'It includes the saved agreement and any saved instructions for this section. ' : ''}${state.setup ? 'The prompt includes your guidance and team purpose.' : 'Unsaved prose stays local.'}</p>
      <div class="tools hint draft-options"></div>
      <textarea aria-label="Guidance" maxlength="4000" placeholder="Optional guidance for this section"></textarea>
      <div class="review"></div><div role="alert"></div>
      <div class="tools">${button('discard', 'Discard', 'quiet')}<div class="grow"></div>${button('review', 'Review prompt', 'primary')}</div>`;
  const get = (selector) => panel.querySelector(selector);
  const ais = available(state);
  const member = rows[tab];
  const ai = preferred(ais, member?.ai);
  let selection = ai && ai === member?.ai ? {...member} : newSettings(state, ai);
  const controls = get('.draft-options');
  const guidance = get('textarea'),
    review = get('.review'),
    next = get('.primary');
  function drawOptions() {
    const fields = selectors(state, selection, (key,label) =>
      `data-draft="${key}" aria-label="Draft ${key==='ai'?'provider':label.toLowerCase()}"`, ais);
    controls.innerHTML = ais.length
      ? `<label>AI${fields.ai}</label><label>Model${fields.model}</label><label>Effort${fields.effort}</label>`
      : 'No AI available for drafting. You can still write this section manually.';
    next.disabled = !selection.ai || !validModel(detected,selection);
  }
  drawOptions();
  let body, result;
  function reset() {
    review.replaceChildren();
    body = null;
    next.textContent = 'Review prompt';
    get('[role=alert]').textContent = '';
  }
  panel.oninput = (e) => {
    e.stopPropagation();
    const key = e.target.dataset.draft;
    if (key === 'ai') {
      selection = newSettings(state, e.target.value);
      drawOptions();
      get('[data-draft=ai]').focus();
    } else if (key) {
      selection[key] = e.target.value;
      next.disabled = !validModel(detected, selection);
    }
    reset();
  };
  panel.onclose = () => {
    controller.abort();
    panel.remove();
  };
  panel.onclick = async (e) => {
    e.stopPropagation();
    if (e.target.dataset.do === 'discard') return panel.close();
    if (e.target !== next) return;
    if (result) {
      if (section === null) state.agreement = result;
      else rows[tab].instructions = result;
      state.dirty = true;
      panel.close();
      render();
      return;
    }
    next.disabled = controls.inert = guidance.disabled = true;
    get('[role=alert]').textContent = '';
    try {
      if (!body) {
        const data = {
          provider: selection.ai, model: selection.model, effort: selection.effort,
          section,
          template: saved ? '' : state.draftTemplate ?? agreements[template],
          ...(saved && {
            savedAgreement: saved.agreement ?? '',
            savedInstructions:
              section === null
                ? ''
                : (saved.members[section]?.instructions ??
                  state.generatedSections?.[state.editingName]?.[section] ??
                  ''),
          }),
          guidance: guidance.value,
          roster: rows.map((row, i) => ({
            name: row.name,
            jobTitle: row.title,
            ...reportingLine(i),
          })),
        };
        const approved = await request('/draft-preview', data);
        body = { ...data, approved };
        review.innerHTML = `<h3>Prompt for ${providers[approved.provider]}</h3><p>${esc(summary(detected,{...approved,ai:approved.provider}))}</p><pre>${esc(approved.prompt)}</pre>`;
        next.textContent = 'Send to ' + providers[approved.provider];
      } else {
        next.textContent = 'Drafting…';
        const reply = await transport.request('/api/teams/draft', {
          method: 'POST',
          body: JSON.stringify(body),
          signal: controller.signal,
        });
        result = reply.text;
        guidance.hidden = true;
        review.innerHTML = `<div class="comparison"><div><h3>Current</h3><pre>${esc(current)}</pre></div>
            <div><h3>Suggested</h3><pre>${esc(result)}</pre></div></div>`;
        next.textContent = 'Use suggestion';
      }
    } catch (error) {
      reset();
      get('[role=alert]').textContent = error.message;
    } finally {
      next.disabled = false;
      controls.inert = guidance.disabled = !!result;
    }
  };
  dialog.append(panel);
  panel.showModal();
}

export function instructions(state) {
  const { rows, tab, preview, team, template, agreement } = state;
  const member = rows[tab];
  const file = preview.find((p) => p.name === member?.name);
  return `<div class="row"><div><h2>How should ${esc(team)} work together?</h2><p>Review the shared agreement and each member’s responsibilities.</p></div>
      <select aria-label="Local agreement template" data-field="template">${Object.keys(agreements)
        .map((t) => option(t, t, template))
        .join('')}</select></div>
      <div class="split">${instructionTree(state)}
      <div><div class="row"><h3>${member ? esc(member.name + ' · ' + member.title) : esc(template)}</h3>${button('write', 'Draft with AI')}</div>
      ${member ? `<small>${esc(summary(state.detected,member))}</small>` : ''}
      <textarea data-field="instructions" aria-label="Instructions">${esc(member ? responsibilities(state, tab) : agreement)}</textarea>
      ${file ? `<details><summary>Preview ${file.destination}</summary><pre></pre></details>` : '<small>Local editing · AI drafting is optional</small>'}</div></div>`;
}

export function selectTemplate(state, value) {
  if (state.agreement === agreements[state.template] || confirm('Replace the edited shared agreement?')) {
    state.template = value;
    state.agreement = agreements[value];
    state.tab = AGREEMENT_TAB;
  }
}

export function editInstructions(state, value) {
  if (state.tab === AGREEMENT_TAB) state.agreement = value;
  else state.rows[state.tab].instructions = value;
}
