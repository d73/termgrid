import {samples} from './team-samples.js';
import {selectors, summary} from './team-choices.js';
import {esc,option,providers} from './team-ui.js';
import {hierarchy} from './team-model.js';
const steps=[
 ['Team name',"What's the name of your team?",''],
 ['Team type',name=>`What kind of team will ${esc(name)} be?`,'Choose a team type to tailor your suggested roles and structure.'],
 ['Team purpose','What should your team achieve?', "Describe the outcome you want and who it’s for."],
 ['Team size','How many agents do you need?','Choose a starting headcount. You can adjust it later.'],
 ['Choose AIs','Which AIs would you like to use?','Select one or more AIs for your team.'],
 ['Hire agents','Meet your new hires','Choose an AI and model for each agent.'],
 ['Reporting lines','Who reports to whom?','Drag onto a teammate to group them, or onto the strip below to report to them. You can also select a card, then a destination.'],
 ['Responsibilities','What does each role own?','Write your own text or edit a sample. Ask AI for help at any time.'],
 ['Terminal layout','Where will everyone sit?','Drag terminals between workspaces or use the move menu on each terminal.']
];
const art=[
 '<rect x="17" y="6" width="53" height="40" rx="6" fill="#a4c4ff" transform="rotate(7 43 26)"/><g transform="rotate(-6 32 33)"><rect x="5" y="12" width="55" height="41" rx="6" fill="#3268ed"/><path d="M6 23h53M13 18h1m5 0h1m5 0h1M23 32l-6 5 6 5m18-10 6 5-6 5m-6-14-6 17" stroke="white" stroke-width="2.6"/></g>',
 '<g transform="rotate(-14 36 31)"><path d="M10 30h14l6 23-11 1Z" fill="#bc4210"/><rect x="4" y="17" width="30" height="22" rx="7" fill="#ff7634"/><path d="M22 17 55 6v44L22 39Z" fill="#ffac65"/><ellipse cx="55" cy="28" rx="7" ry="22" fill="#ed601b"/><path stroke="#ef6b1e" stroke-width="3" d="M66 28h9M65 17l6-4M65 39l6 4"/></g>',
 '<path fill="#90ded5" d="M30 16h33q9 0 9 9v15q0 8-9 8v9l-12-9H30Z"/><path fill="#009b91" d="M4 16q0-9 10-9h31q10 0 10 9v15q0 9-10 9H24l-12 9v-9q-8-1-8-9Z"/><path stroke="white" stroke-width="6" stroke-dasharray="5 5" d="M17 23h25"/>',
 '<rect fill="#9977fc" x="7" y="4" width="22" height="22" rx="6"/><rect fill="#c3b2ff" x="36" y="4" width="22" height="22" rx="6"/><rect fill="#7350ea" x="7" y="33" width="22" height="22" rx="6"/><path stroke="#7753ec" stroke-width="5" d="M47 34v21M36 44h22"/>'
];
const btn=(op,label,i=0,attrs='')=>`<button data-op="${op}" data-index="${i}" ${attrs}>${label}</button>`;
const field=(name,i)=>`data-bind="${name}" data-index="${i}"`;
const initials=name=>esc(name.trim().split(/\s+/).slice(0,2).map(t=>t[0]).join('').toUpperCase()||'?');
function hires(s,g,ais){
  return '<div class="hires">'+s.rows.map((r,i)=>{
    const fields=selectors(s,r,key=>field(key,i),ais);
    return `<div class="hire">
      <span class="face" aria-hidden="true">${initials(r.name)}</span>
      <label>Name<input maxlength="80" ${field('name',i)} value="${esc(r.name)}"></label>
      <label>Position<input ${field('role',i)} value="${esc(g.roles[i])}"></label>
      <label>AI${fields.ai}</label>
      <label>Model${fields.model}</label>
      <label>Effort${fields.effort}</label>
    </div>`;
  }).join('')+'</div>';
}
function chart(s,g,picked){
  const h=hierarchy(s);
  function branch(i){
    const x=h.node(i), group=i<0, children=h.children(i);
    const pick=btn('pick',group?'⠿ &nbsp; '+esc(x.name):`⠿ <span class="face">${initials(x.name)}</span><span>${esc(x.name)}<small>${esc(g.roles[i])}</small><small>${esc(summary(s.detected,x))}</small></span>`,i,
      `draggable="true" data-carry="${i}" data-dest="${i}" ${group?'':'data-pair'} aria-pressed="${picked===i}"`);
    const tools=group?btn('rename','✎',i,'aria-label="Rename group"')+btn('ungroup','×',i,'aria-label="Ungroup"'):'';
    const card=`<div class="orgCard"><div class="line">${pick}${tools}</div>${btn('report',group?'+ Join group':'↓ Report to agent',i,'data-dest="'+i+'"')}</div>`;
    return `<div class="branch ${group?'folder':''}">${card}${children.length?'<div class="children">'+children.map(branch).join('')+'</div>':''}</div>`;
  }
  return `<div class="line"><small>${s.rows.length} agents · ${s.groups.length} groups</small><span class="push"></span>${s.chartHistory.length?btn('undo','Undo'):''}${btn('suggest','✧ Suggest again')}${btn('group','+ Add group')}</div>
    <div class="org">${btn('report','<b>You · Hiring manager</b>',-1,'data-dest="-1"')}<div class="children">${h.children(-1).map(branch).join('')}</div></div>`;
}
function samplePicker(choices, label, index) {
  if (!choices) return '';
  return `<select data-sample="${index}" aria-label="Samples for ${esc(label)}">
    <option value="">Choose a sample…</option>
    ${choices.map(name=>option(name,name)).join('')}
    <option value="blank">Write my own</option>
  </select>`;
}
function duties(s,g){
  const set=samples[g.type];
  const h=hierarchy(s);
  return `<div class="box">
      <div class="line"><strong>Team agreement</strong><span class="push"></span>${btn('assist','✧ Ask AI',-1)}</div>
      ${samplePicker(set && Object.keys(set.agreements),'team agreement',-1)}
      <textarea aria-label="Team agreement" data-bind="agreement" placeholder="How will you make decisions, review work and share results?">${esc(g.agreement??'')}</textarea>
    </div><div class="line"><small>Group and agent responsibilities are required</small><span class="push"></span>${btn('fill','✧ Fill empty drafts')}</div>`+
    [...s.groups.map(x=>x.id),...s.rows.keys()].map(i=>{
      const x=h.node(i);
      return `<div class="box"><label for="duty-${i}">${esc(x.name)} · ${i<0?'Group':esc(g.roles[i])}${i<0?'':'<small>'+esc(summary(s.detected,x))+'</small>'}</label>
        ${i>=0?samplePicker(set?.roles,x.name,i):''}
        <textarea id="duty-${i}" aria-label="Responsibilities for ${esc(x.name)}" placeholder="Write responsibilities here" ${field('work',i)}>${esc(x.work??x.instructions??'')}</textarea>
        <div class="line">${btn('assist','✧ Ask AI',i)}<span class="push"></span>${btn('approve',g.approved[i]?'✓ OK':'OK',i)}</div></div>`;
    }).join('');
}
function layout(s,g){
  return `<div class="line"><small>Terminal preview · No live sessions</small><span class="push"></span>${btn('space','+ Workspace')}</div>`+
  g.spaces.map((name,k)=>`<div class="box" data-dest="${k}"><div class="line"><label class="push">Workspace name (required)<input maxlength="80" ${field('space',k)} value="${esc(name)}"></label>${btn('remove','Remove',k,g.spaces.length===1?'disabled':'')}</div>
    <div class="termgrid">${s.rows.map((r,i)=>g.places[i]!==k?'':`<div class="terminal" draggable="true" data-carry="${i}"><strong>⠿ &nbsp;${esc(r.name)}</strong><code>↳ ${esc(g.roles[i])}</code>
      <b>${esc(summary(s.detected,r))}</b>
      <label>Move to<select ${field('place',i)}>${g.spaces.map((v,j)=>option(j,v,k)).join('')}</select></label></div>`).join('')}</div></div>`).join('');
}
export function drawSetup(s,picked,types,options,blocked=false){
  const g=s.setup, n=g.step, [,title,intro]=steps[n];
  const pages=[
    ()=>`<label>Team name<input required maxlength="80" data-bind="team" value="${esc(s.team)}"></label>
      ${g.meetingSpace === undefined ? '' : `<h2 class="space-question">What would you like to call your team's collaboration space?</h2>
        <label>Collaboration space name<input required maxlength="40" data-bind="meetingSpace" aria-describedby="meeting-help" placeholder="e.g. The Clubhouse" value="${esc(g.meetingSpace)}"></label>
        <small id="meeting-help">This name is what you will call your team chatroom</small>`}`,
    ()=>'<div class="choices">'+types.map(([t,sub],i)=>btn('type',`<svg viewBox="0 0 76 60" fill="none" aria-hidden="true">${art[i]}</svg><span class="radio">${i===g.type?'✓':''}</span><strong>${t}</strong><small>${sub}</small>`,i,'aria-pressed="'+(i===g.type)+'"')).join('')+'</div>'+
      (g.type===3?`<label>Team type (required)<input data-bind="custom" maxlength="64" value="${esc(g.custom)}"></label>`:''),
    ()=>`<label>Team purpose (required)<textarea maxlength="3500" data-bind="purpose">${esc(g.purpose)}</textarea></label><div class="line"><small>Review the prompt before sending.</small><span class="push"></span>${btn('assist','✧ Enhance with AI')}</div>`,
    ()=>`<div class="counter">${btn('size','−',-1)}<input type="number" aria-label="Number of agents" min="1" max="32" data-bind="size" value="${esc(g.size)}">${btn('size','+ ',1)}</div><p>Choose 1–32 agents.</p>`,
    ()=>options.length?options.map(ai=>`<label class="ai-choice"><input type="checkbox" data-bind="provider" value="${esc(ai)}" ${g.ais.includes(ai)?'checked':''}>${esc(providers[ai]||ai)}</label>`).join(''):
      '<p>No AI CLIs detected. Install a supported CLI or connect an agent via ACP, then go back and try again.</p>',
    ()=>hires(s,g,options.filter(ai=>g.ais.includes(ai))),()=>chart(s,g,picked),()=>duties(s,g),()=>layout(s,g)
  ];
  return `<div class="guide"><div class="mast"><button data-do="manage">Team Builder</button>${n?`<span class="team-name">${esc(s.team)}</span>`:''}<span class="push"></span><button data-do="draft">Save draft</button><button data-do="cancel" aria-label="Close Team Builder">×</button></div>
    <div class="shell"><div class="rail"><small>Team setup</small><div class="progress" role="navigation" aria-label="Team setup">${steps.map(([name],i)=>btn('go',`<span>${i<n?'✓':i+1}</span><b>${name}</b>`,i,`aria-label="${i===0?'Name your team':name}" ${i===n?'aria-current="step"':''} ${i>n?'disabled':''}`)).join('')}</div></div>
    <div class="sheet ${n===5||n===6?'wide':''}"><div class="phase">Step ${n+1} of ${steps.length}</div><h1 id="team-heading" autofocus tabindex="-1">${typeof title==='function'?title(s.team):title}</h1>${intro?`<p>${intro}</p>`:''}
    <div class="fields">${pages[n]()}</div><div role="alert" tabindex="-1"></div>
    <div class="foot">${n?btn('back','← &nbsp; Back'):''}<span class="push"></span>${btn('next',n===steps.length-1?'Save team':(n===2?'OK':'Continue')+' &nbsp; →',0,blocked || (n===4&&!g.ais.length)?'disabled':'')}</div></div></div></div>`;
}
