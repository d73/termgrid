import {esc, option, providers} from './team-ui.js';
import {read, defaults} from './suite/settings.js';

export const aiName = ai => providers[ai] || ai;

export function available({detected, efforts, setup}) {
  const ids = Object.keys(detected.catalog ?? efforts ?? {});
  return ids.filter(ai => (detected.catalog?.[ai] || detected[ai]) &&
    (!setup?.ais || setup.step < 4 || setup.ais.includes(ai)))
    .sort((a,b) => aiName(a).localeCompare(aiName(b), undefined, {sensitivity:'base'}));
}

export function preferred(ais, current) {
  const preference = defaults().provider;
  return [current, preference, 'codex'].find(ai => ais.includes(ai)) || ais[0] || '';
}

export function isGemini(model){
  return /^gemini(?:[- ._]|$)/i.test(model||'');
}
// Providers don't consistently publish dates. Preserve their order for tied
// versions and unversioned names, including effort variants of the same model.
function modelVersion(name){
  const date=name.match(/\b(20\d{2})-?(\d{2})-?(\d{2})\b/);
  const version=name.replace(date?.[0]||'','').match(/\d+(?:[._-]\d+)*/);
  return {parts:version?version[0].split(/[._-]/).map(Number):[],date:date?Number(date.slice(1).join('')):0};
}
function newestFirst(a,b){
  const left=modelVersion(a), right=modelVersion(b);
  for(let i=0;i<Math.max(left.parts.length,right.parts.length);i++){
    const diff=(right.parts[i]||0)-(left.parts[i]||0);
    if(diff)return diff;
  }
  return right.date-left.date;
}

export function validModel(detected, row) {
  return row.ai !== 'agy' || isGemini(row.model || detected.defaults?.agy?.model);
}

export function newSettings(state, ai = preferred(available(state))) {
  const model = read('model.'+ai, '');
  const effort = read('effort.'+ai, '');
  return {ai, model: ai === 'agy' && !isGemini(model) ? '' : model,
    effort: state.efforts?.[ai]?.includes(effort) ? effort : ''};
}

export function choices({detected, efforts}, {ai, model}) {
  const cli = detected.defaults?.[ai] ?? {};
  const models = new Set([...(detected.catalog?.[ai]?.models ?? []), cli.model, read('model.'+ai,''), model]);
  const list = [...models].filter(m => m && (ai !== 'agy' || isGemini(m))).sort(newestFirst);
  const levels = efforts?.[ai] ?? [];
  const defaultLabel = value => value ? 'Default ('+value+')' : 'Default';
  return {
    models: [['', cli.model ? defaultLabel(cli.model) : 'CLI default'], ...list.map(m=>[m,m])],
    efforts: [['', defaultLabel(cli.effort)], ...levels.map(e=>[e,e])],
    needsModel: !validModel(detected, {ai}),
  };
}

export function selectors(state, row, field, ais = available(state)) {
  const {models, efforts, needsModel} = choices(state, row);
  const missing = !ais.includes(row.ai);
  const invalid = !validModel(state.detected, row);
  const placeholder = label => `<option value="" disabled selected>${esc(label)}</option>`;
  const aiOptions = ais.map(ai=>option(ai,aiName(ai),row.ai)).join('');
  const modelOptions = models.filter(([id])=>id || !needsModel)
    .map(([id,label])=>option(id,label,row.model)).join('');
  return {
    ai: `<select ${field('ai','AI')}>${missing ? placeholder(row.ai ? aiName(row.ai)+' (unavailable)' : 'Choose an AI') : ''}${aiOptions}</select>`,
    model: `<select ${field('model','Model')}>${invalid ? placeholder('Choose a Gemini model') : ''}${modelOptions}</select>`,
    effort: `<select ${field('effort','Effort')} ${efforts.length===1?'disabled':''}>${efforts.map(([id,label])=>option(id,label,row.effort)).join('')}</select>`,
  };
}

export function summary(detected, row) {
  const cli = detected?.defaults?.[row.ai] ?? {};
  return [aiName(row.ai), row.model || cli.model || 'CLI default', row.effort || cli.effort || 'Default'].join(' · ');
}

export function providerPreferences(load) {
  return async (content,field,details) => {
    const slot = document.createElement('div');
    slot.textContent = 'Checking available AIs…';
    content.append(slot);
    try {
      const detected = await load();
      if (!slot.isConnected) return;
      const state = {detected, efforts:detected.efforts};
      const ais = available(state);
      slot.replaceChildren();
      if (!ais.length) {
        slot.textContent = 'No AI CLIs or prior ACP connections detected.';
        return;
      }
      if (!details) {
        const selected = defaults().provider;
        field(slot,'provider','Preferred AI',ais.includes(selected)?selected:'',
          [['','Automatic'],...ais.map(ai=>[ai,aiName(ai)])]);
        return;
      }
      for (const ai of ais) {
        const row = newSettings(state,ai);
        const {models,efforts,needsModel} = choices(state,row);
        const heading = document.createElement('h3');
        heading.textContent = aiName(ai);
        slot.append(heading);
        if (needsModel) models[0][1] = 'Choose a Gemini model';
        const model = field(slot,'model.'+ai,'Model',row.model,models);
        model.options[0].disabled = needsModel;
        field(slot,'effort.'+ai,'Effort',row.effort,efforts).disabled = efforts.length===1;
      }
    } catch {
      slot.textContent = 'Could not load AI choices. Reopen this section to retry.';
    }
  };
}
