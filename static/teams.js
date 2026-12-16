import { chooseProject } from './team-projects.js';
import { showAgents } from './team-retirement.js';
import { pickLayout } from './team-import.js';
import { autoRetile, intersects } from './grid.js';

// Team creation is isolated from the live terminal workspace until explicit launch.
const steps = ['Members', 'Reporting', 'Instructions', 'Layout'];
const providers = { claude: 'Claude', codex: 'Codex', agy: 'Agy' };
const agreements = {
  'Software development': 'Agree on scope before starting. Keep changes focused and review each change before handoff.\n\nReport what changed, how you tested it and any open questions. Escalate blockers early. Mark work complete only after verification.',
  'General purpose': 'Confirm the desired outcome with your manager. Agree on responsibilities and deadlines.\n\nShare progress, flag blockers and hand off results for review. Confirm remaining questions before closing the work.',
  'Blank': '',
};
const esc = value => String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;')
  .replaceAll('>', '&gt;').replaceAll('"', '&quot;');
function icon(ai) {
  const badge = ai === 'agy' ? 'antigravity' : ai === 'claude' ? 'claude' : 'codex';
  return `<span class="avatar ${badge}"><img alt="" src="/static/assets/badges/${badge}.svg"></span>`;
}
const option = (value, label, selected) => `<option value="${esc(value)}" ${value === selected ? 'selected' : ''}>${esc(label)}</option>`;
const button = (action, label, cls = '', extra = '') =>
  `<button data-do="${action}" class="${cls}" ${extra}>${esc(label)}</button>`;
const blank = (name = '', ai = 'codex', title = '') => ({name, ai, title, model: '', effort: ''});
const draftKey = 'termgrid.buildTeam.v1';

export async function openTeams(transport, build) {
  if (document.querySelector('.team-wizard')) return;
  const request = (method, body) => transport.request('/api/teams' + method,
    body ? {method: 'POST', body: JSON.stringify(body)} : {});
  const [snapshot, detected] = await Promise.all([request(''), request('/providers')]);
  if (document.querySelector('.team-wizard')) return;
  let {directory, revision, localTeam} = snapshot;
  let {activeTeam} = snapshot;
  const saved = Object.keys(directory.teams);
  const owners = new Map(saved.flatMap(n => Object.keys(directory.teams[n].members).map(agent => [agent,n])));
  let editingName = null, manual = false, imported = null, receipt = null;
  const history = [], chartHistory = [];
  const manager = i => leader === -2 ? rows[i].manager ?? -1 : leader === i ? -1 : leader;
  const indices = () => [...rows.keys()];
  const children = i => indices().filter(j => manager(j) === i);
  const branch = i => [i, ...children(i).flatMap(branch)];
  const ordered = () => children(-1).flatMap(branch);
  const owner = name => owners.get(name) !== editingName && owners.get(name);
  const assigned = name => `${name} belongs to ${owner(name)}. Choose a new name.`;
  const dialog = document.createElement('dialog');
  dialog.className = 'team-wizard';
  dialog.setAttribute('aria-labelledby', 'team-heading');
  const find = selector => dialog.querySelector(selector);
  const post = async (route, body) => {
    dialog.inert = true;
    try { return await request(route, body); } finally { dialog.inert = false; }
  };
  let draft;
  try { draft = JSON.parse(localStorage.getItem(draftKey)); } catch { /* storage may be disabled */ }
  let page = build || (!saved.length && !Object.keys(directory.agents).length && !draft) ? 0 : -1;
  let rows = [blank()], team = '', leader = -1, seats = [], tab = -1, swap = null;
  let template = Object.keys(agreements)[0], agreement = agreements[template], preview = [], path = '';
  let dirty = false, resumed = false;

  function problem(message) {
    const error = find('[role=alert]');
    error.textContent = message;
    error.focus();
  }

  function candidate() {
    const name = team.trim();
    if (!name) throw new Error('Enter a team name.');
    if (!editingName && saved.some(n => n.toLowerCase() === name.toLowerCase())) throw new Error('Choose a unique team name.');
    if (!rows.length) throw new Error('Add at least one member.');
    const next = structuredClone(directory);
    const members = Object.create(null);
    const usedNames = new Map();
    for (const [i, row] of rows.entries()) {
      if (!row.name || !row.title.trim()) throw new Error(`Enter a name and job title for member ${i + 1}.`);
      if (!/^[A-Za-z][A-Za-z0-9_-]*$/.test(row.title.trim()) || /^(rules|worker[1-8])$/i.test(row.title.trim())) {
        throw new Error(`Check the job title for ${row.name}. Use a role like Reviewer or Team_Lead. Rules and Worker1–Worker8 are reserved.`);
      }
      const key = row.name.normalize('NFKC').toLowerCase();
      if (usedNames.has(key)) throw new Error(`Names ${usedNames.get(key)} and ${row.name} conflict. Choose a different name for member ${i+1}.`);
      usedNames.set(key, row.name);
      const existing = Object.keys(directory.agents).find(n => n.toLowerCase() === row.name.toLowerCase());
      if (existing && owner(existing)) throw new Error(assigned(existing));
      if (existing && !row.existing) throw new Error(`${existing} is reserved. Choose a new name.`);
      const previous = editingName && directory.teams[editingName].members[row.name];
      if (row.existing && !previous) throw new Error('Use a new agent name.');
      const settings = {ai: row.ai};
      if (row.existing && (row.status==='on_leave' || directory.agents[row.name].status==='active'))
        settings.status = row.status||'active';
      if (row.model.trim()) settings.model = row.model.trim();
      if (row.effort) settings.effort = row.effort;
      next.agents = {...next.agents, [row.name]: settings};
      const member = {jobTitle: row.title.trim()};
      if (manager(i)>=0 || !previous || 'reportsTo' in previous) member.reportsTo = rows[manager(i)]?.name ?? null;
      if (responsibilities(i) || !previous || 'instructions' in previous) member.instructions = responsibilities(i);
      members[row.name] = member;
    }
    const order = (seats.length ? seats : indices()).map(i => rows[i].name);
    const original = editingName && directory.teams[editingName];
    const profile = {members};
    if(imported){
      profile.imported=imported;
      profile.paneIds=Object.fromEntries(rows.map(r=>[r.name,r.id]));
    }
    if (!original || original.order || order.some((n,i)=>n!==rows[i].name)) profile.order=order;
    if (!original || agreement || 'agreement' in original) profile.agreement=agreement;
    if (rows.some(row=>row.position)) profile.positions=Object.fromEntries(rows.map(r=>[r.name,r.position]));
    if (original) {
      const used = new Set(rows.map(r=>r.id));
      let id=1;
      for (const row of rows.filter(r=>!r.id)) {
        while (used.has('member-'+id)) id++;
        row.id='member-'+id++;
      }
      if (original.paneIds || seats.some((j,i)=>rows[j].id!=='member-'+(i+1)))
        profile.paneIds=Object.fromEntries(rows.map(r=>[r.name,r.id]));
    }
    next.teams = {...next.teams, [name]: profile};
    return {name, directory: next, revision, receipt};
  }

  function responsibilities(i) {
    const row = rows[i];
    return row.instructions ?? (children(i).length && manager(i)<0
      ? 'Coordinate requests, assign work, review results and report completion to the human manager.'
      : `Carry out the work of the ${row.title} on ${team.trim()}. Confirm scope, report blockers and hand off results to ${manager(i) < 0 ? 'the human manager' : rows[manager(i)].name}.`);
  }

  function roster() {
    return `<div class="row"><div><h2>Who’s on the team?</h2><p>Choose a unique name for each agent. Each agent belongs to one team.</p></div>
      <label>Team name<input data-field="team" ${editingName?"disabled":""} value="${esc(team)}" placeholder="Team name" maxlength="80"></label></div>
      ${editingName?`<p class="hint">${editingName===activeTeam?'Stop this team before changing availability.':'Members on leave keep their seats and stay offline. Returning makes them eligible at the next launch.'}</p>`:''}
      <div class="scroll"><table class="${editingName?'edit-roster':''}"><thead><tr><th>Name</th><th>AI</th><th>Model</th><th>Effort</th><th>Job title</th>${editingName?'<th>Availability</th>':''}<th></th></tr></thead><tbody>
      ${rows.map((r, i) => {
        const field = (key, text) => `${receipt&&key!=='name'?'disabled':''} data-field="${key}" aria-label="${text} ${i + 1}"`;
        return `<tr data-row="${i}"><td><input ${field('name','Name')} ${r.existing?'disabled':''} value="${esc(r.name)}" maxlength="80" placeholder="Name">
          </td>
          <td><div class="person">${icon(r.ai)}<select ${field('ai','AI')}>${Object.entries(providers).map(([k,v])=>option(k,v,r.ai)).join('')}</select></div></td>
          <td><input ${field('model','Model')} value="${esc(r.model)}" placeholder="Provider default"></td>
          <td><select ${field('effort','Effort')} ${(r.ai === 'agy' ? 'disabled title="Effort unavailable for Agy"' : '')}>
          ${['','low','medium','high',r.ai === 'claude' ? 'max' : 'xhigh'].map(e=>option(e,e || 'Default',r.effort)).join('')}</select></td>
          <td><input ${field('title','Job title')} value="${esc(r.title)}" placeholder="Job title" list="team-titles"></td>
          ${editingName?`<td>${r.existing?`<select class="availability" data-field="status" aria-label="Availability of ${esc(r.name)}" ${activeTeam===editingName?'disabled':''}>
            ${option('active','Active',r.status)}${option('on_leave','On leave',r.status)}</select>`:'Active'}</td>`:''}
          <td>${imported?'':button('copy','⧉','quiet',`title="Duplicate settings" aria-label="Duplicate member ${i+1}"`)+button('remove','×','quiet',`aria-label="Remove member ${i+1}"`)}</td></tr>`;
      }).join('')}</tbody></table></div>
      <datalist id="team-titles">${[...new Set([...Object.values(directory.teams).flatMap(t=>Object.values(t.members).map(m=>m.jobTitle)), ...rows.map(r=>r.title).filter(Boolean)])].map(t=>`<option value="${esc(t)}"></option>`).join('')}</datalist>
      ${imported && rows.length?`<div class="hint">${receipt?'AI settings and titles can be edited after saving. ':''}Imported pane IDs and startup dependencies are preserved.</div>`:`
      <div class="tools">${button('add','＋ Add agent')}
        ${editingName?'':button('trio','Use Trio preset','quiet')+button('import','Import layout')}<div class="grow"></div><small>${rows.length} member${rows.length===1?'':'s'}</small></div>
      <small>Paste multiple names or tab-separated rows into an empty Name field. Use the column order above.</small>`}
      <div class="hint">${Object.entries(providers).map(([key,label])=>label+' '+(detected[key]?'detected':'missing')).join(' · ')}
      ${button('refresh','Refresh','quiet')}${Object.values(directory.agents).some(a=>a.originalName)?'<p>Reused names get fresh local folders. Check aiChat history and permissions separately.</p>':''}<p>Use a single role name such as Reviewer or Team_Lead. Leave model blank for provider defaults.</p></div>`;
  }

  function reporting() {
    const tree = i => {
      const row=rows[i];
      return `<li><div class="node" draggable="true" data-drop="${i}">⠿ ${icon(row.ai)}
        <div class="grow"><b>${esc(row.name)}</b><small>${esc(row.title)}</small></div>
        <label>Reports to <select data-field="parent" data-index="${i}" aria-label="Manager of ${esc(row.name)}">
        ${option(-1,'You',manager(i))}${indices().filter(j=>!branch(i).includes(j)).map(j=>option(j,rows[j].name,manager(i))).join('')}
        </select></label></div>${children(i).length?`<ul>${children(i).map(tree).join('')}</ul>`:''}</li>`;
    };
    const node = r => `<div class="node">${icon(r.ai)}<div><b>${esc(r.name)}</b><small>${esc(r.title)}</small></div></div>`;
    return `<div class="row"><div><h2>Who reports to whom?</h2><p>Choose Custom to organize multiple groups or reporting levels.</p></div>
      <select data-field="leader" aria-label="Reporting structure">${option(-1,'Flat team',leader)}
      ${rows.map((r,i)=>option(i,'Single leader · '+r.name,leader)).join('')}${option(-2,'Custom',leader)}</select></div>
      ${leader===-2?`<div class="tree"><div class="row"><span class="you" data-drop="-1">You</span>
      <small>Drag a member onto a manager or choose Reports to.</small></div><ul>${children(-1).map(tree).join('')}</ul></div>`:`
      <div class="chart"><div class="you">You</div><div class="stem"></div>
      ${leader<0?'':node(rows[leader]) + (rows.length>1?'<div class="stem"></div>':'')}
      <div class="leaf">${rows.filter((_,i)=>i!==leader).map(r=>`<div><div class="stem"></div>${node(r)}</div>`).join('')}</div></div>
      `}
      <div class="tools"><p class="grow">Reporting guides instructions. Permissions stay the same.</p>
      ${button('undoChart','Undo','',chartHistory.length?'':'disabled')}${button('flat','Reset to flat')}</div>`;
  }

  function draftSection(){
    const panel=document.createElement('dialog');
    panel.className='writing';
    const section=rows[tab]?.name??null;
    const current=section===null?agreement:responsibilities(tab);
    const controller=new AbortController();
    panel.innerHTML=`<h2>Draft · ${esc(section??'Team agreement')}</h2>
      <p>Review the prompt before sending. Your current edits stay local.</p>
      <div class="tools hint"><label>Provider <select aria-label="Draft provider">
      ${['codex','claude'].map(k=>option(k,providers[k],detected.codex?'codex':'claude')).join('')}</select></label>
      <small>Uses the selected CLI’s default model and quota.</small></div>
      <textarea aria-label="Guidance" maxlength="4000" placeholder="Optional guidance for this section"></textarea>
      <div class="review"></div><div role="alert"></div>
      <div class="tools">${button('discard','Discard','quiet')}<div class="grow"></div>${button('review','Review prompt','primary')}</div>`;
    const get=selector=>panel.querySelector(selector);
    const provider=get('select'),guidance=get('textarea'),review=get('.review'),next=get('.primary');
    let body,result;
    function reset(){
      review.replaceChildren();body=null;
      next.textContent='Review prompt';get('[role=alert]').textContent='';
    }
    panel.oninput=e=>{e.stopPropagation();reset();};
    panel.onclose=()=>{controller.abort();panel.remove();};
    panel.onclick=async e=>{
      e.stopPropagation();
      if(e.target.dataset.do==='discard')return panel.close();
      if(e.target!==next)return;
      if(result){
        if(section===null)agreement=result;else rows[tab].instructions=result;
        dirty=true;panel.close();render();return;
      }
      next.disabled=provider.disabled=guidance.disabled=true;
      get('[role=alert]').textContent='';
      try{
        if(!body){
          const data={provider:provider.value,section,template:agreements[template],guidance:guidance.value,
            roster:rows.map((row,i)=>({name:row.name,jobTitle:row.title,reportsTo:rows[manager(i)]?.name??'You'}))};
          const approved=await request('/draft-preview',data);
          body={...data,approved};
          review.innerHTML=`<h3>Prompt for ${providers[approved.provider]}</h3><pre>${esc(approved.prompt)}</pre>`;
          next.textContent='Send to '+providers[approved.provider];
        }else{
          next.textContent='Drafting…';
          const reply=await transport.request('/api/teams/draft',{method:'POST',body:JSON.stringify(body),signal:controller.signal});
          result=reply.text;
          guidance.hidden=true;
          review.innerHTML=`<div class="comparison"><div><h3>Current</h3><pre>${esc(current)}</pre></div>
            <div><h3>Suggested</h3><pre>${esc(result)}</pre></div></div>`;
          next.textContent='Use suggestion';
        }
      }catch(error){reset();get('[role=alert]').textContent=error.message;}
      finally{next.disabled=false;provider.disabled=guidance.disabled=!!result;}
    };
    dialog.append(panel);
    panel.showModal();
  }

  function instructions() {
    const member = rows[tab];
    const file = preview.find(p=>p.name===member?.name);
    return `<div class="row"><div><h2>How should ${esc(team)} work together?</h2><p>Review the shared agreement and each member’s responsibilities.</p></div>
      <select aria-label="Local agreement template" data-field="template">${Object.keys(agreements).map(t=>option(t,t,template)).join('')}</select></div>
      <div class="split"><aside>${[-1,...rows.keys()].map(i=>button('member',i<0?'Team agreement':rows[i].name,i===tab?'on':'',`data-index="${i}"`)).join('')}</aside>
      <div><div class="row"><h3>${member?esc(member.name+' · '+member.title):esc(template)}</h3>${button('write','Draft with AI')}</div>
      <textarea data-field="instructions" aria-label="Instructions">${esc(member?responsibilities(tab):agreement)}</textarea>
      ${file?`<details><summary>Preview ${file.destination}</summary><pre></pre></details>`:'<small>Local editing · AI drafting is optional</small>'}</div></div>`;
  }

  function layout() {
    const spaces=[...new Set(preview.map(p=>p.workspace))];
    const selected=preview[swap];
    return `<div class="row"><div><h2>Arrange terminals</h2><p>Drag or select two panes to swap. Select one to move or resize it.</p></div>
      <div class="tools">${button('undo','Undo','',history.length?'':'disabled')}${imported?'':button('reset','Reset layout')}</div></div>
      ${imported?`<div class="hint">${imported.shells.map(s=>esc(s.position.workspace+' · '+s.name+' ('+s.template+')')).join(' &nbsp; / &nbsp; ')}</div>`:
        `<div class="tools hint">${button('balanced','Balanced')}${button('hierarchy','Hierarchy')}${button('groups','Group workspaces')}</div>`}
      ${selected?`<div class="tools placement"><b>${esc(selected.name)}</b>
        <label>Workspace<input data-place="workspace" value="${esc(selected.workspace)}" maxlength="80"></label>
        ${['x','y','w','h'].map((k,i)=>`<label>${['X','Y','Width','Height'][i]}<input type="number" data-place="${k}" value="${selected.rect[k]}"></label>`).join('')}
        ${button('place','Apply','primary')}</div>`:''}
      ${spaces.map(space=>`<div class="hint"><b>${esc(space)}</b></div>
      <div class="seats">${preview.map((p,i)=>{
        if(p.workspace!==space)return '';
        const r=rows.find(row=>row.name===p.name);
        return `<button draggable="true" data-drop="${i}" class="seat ${p.onLeave?'absent':''}" data-do="swap" data-index="${i}" aria-pressed="${swap===i}">
        <span class="row"><span class="person">${icon(r.ai)}<b>${esc(p.name)}</b><small>${esc(r.title)}</small></span>⠿</span>
        ${p.onLeave?'<code>On leave · Seat reserved</code>':`<code><strong>❯</strong> ${providers[r.ai]} &nbsp;▏</code>`}</button>`;
      }).join('')}</div>`).join('')}`;
  }

  function rememberPositions() {
    for(const p of preview) rows.find(r=>r.name===p.name).position={workspace:p.workspace,...p.rect};
    for(const row of rows)if(!row.position)fillSeat(row);
  }
  function tile(group,workspace) {
    const rects=autoRetile(Object.fromEntries(group.map((i,y)=>[i,{x:0,y}])));
    for(const i of group)rows[i].position={workspace,...rects[i]};
  }
  function restore(state) {
    seats=state.seats;manual=state.manual;
    rows.forEach((r,j)=>r.position=state.positions[j]);
  }
  async function arrange(action,i) {
    if(action==='swap'&&(swap===null||swap===i)){swap=swap===null?i:null;return;}
    const before={manual,seats:[...seats],positions:rows.map(r=>r.position)};
    try {
      if(action==='undo')restore(history.at(-1));
      else if(action==='reset'||action==='hierarchy')resetSeats();
      else if(action==='balanced'){seats=indices();tile(seats,'AI');manual=true;}
      else if(action==='groups'){
        seats=ordered();
        children(-1).forEach((root,k)=>tile(branch(root),'Group '+(k+1)));
        manual=true;
      }else{
        rememberPositions();
        const a=rows.findIndex(r=>r.name===preview[swap].name);
        if(action==='place'){
          rows[a].position=Object.fromEntries([...dialog.querySelectorAll('[data-place]')].map(el=>
            [el.dataset.place,el.type==='number'?el.valueAsNumber:el.value.trim()]));
        }else{
          const b=rows.findIndex(r=>r.name===preview[i].name);
          [rows[a].position,rows[b].position]=[rows[b].position,rows[a].position];
          const first=seats.indexOf(a),second=seats.indexOf(b);
          [seats[first],seats[second]]=[b,a];
        }
        manual=true;
      }
      await refreshPreview();
      if(action==='undo')history.pop();else history.push(before);
      swap=null;dirty=true;
    }catch(error){restore(before);throw error;}
  }

  async function reviewStop(incoming,project) {
    const payload={outgoing:activeTeam,incoming,project};
    const panel=document.createElement('dialog');
    panel.className='writing shutdown';
    panel.setAttribute('aria-label','Review sessions');
    const refresh=async()=>{
      const confirm=await request('/transition',payload);
      if(!dialog.open)return;
      const sessions=confirm.sessions.panes;
      panel.innerHTML=`<h2>${incoming?'Switch from '+esc(activeTeam)+' to '+esc(incoming)+'?':'Stop '+esc(activeTeam)+'?'}</h2>
         ${project?`<p>Project · ${esc(project.path)}</p>`:''}
        <p>This closes every terminal in ${esc(activeTeam)}. Save any unfinished work first.</p>
        <div class="scroll">${sessions.map(p=>`<div class="row"><b>${esc(p.name)}</b>
        <span>${esc(p.status==='running'?'Running · Activity unknown':p.status[0].toUpperCase()+p.status.slice(1))}</span></div>`).join('')||'<p>No terminal sessions</p>'}</div>
        <p>${incoming?esc(incoming)+' passed preflight. It will start only after shutdown is verified.':'Your roster and settings will be kept.'}</p>
        <div role="alert"></div><div class="tools">${button('cancel','Cancel','quiet')}${button('wait','Wait and recheck')}
        <div class="grow"></div>${button('stop',incoming?'Stop and switch':'Stop team','primary')}</div>`;
      panel.onclick=async e=>{
        e.stopPropagation();
        const action=e.target.dataset.do;
        if(action==='cancel')return panel.close();
        if(!['wait','stop'].includes(action))return;
        panel.querySelectorAll('button').forEach(b=>b.disabled=true);
        if(action==='stop'){result=confirm;panel.close();return;}
        try{await refresh();}
        catch(err){
          panel.querySelector('[role=alert]').textContent=err.message;
          panel.querySelectorAll('button:not(.primary)').forEach(b=>b.disabled=false);
        }
      };
    };
    let result=null;
    dialog.inert=true;
    try{await refresh();}finally{dialog.inert=false;}
    dialog.append(panel);
    panel.showModal();
    await new Promise(resolve=>panel.onclose=resolve);
    panel.remove();
    return result?{...payload,confirm:result}:null;
  }

  function list() {
    return `<div class="row"><h2>Saved teams</h2><div class="tools">${button('agents','Agents')}${button('import','Import layout')}${button('new','New team','primary')}</div></div>
      ${draft ? button('resume','Resume draft') : ''}
      ${localTeam?`<div class="row hint"><p>Keep a separate window open to verify shutdown and switch teams.</p>${button('manage','Open team controls')}</div>`:''}
      ${saved.map((n,i)=>`<div class="row summary"><div><b>${esc(n)}</b><p>${Object.keys(directory.teams[n].members).length} member${Object.keys(directory.teams[n].members).length===1?'':'s'}</p></div>
        <div class="tools">${button('projects','Projects','',`data-index="${i}" aria-label="Projects for ${esc(n)}"`)}${button('edit','Edit','',`data-index="${i}" aria-label="Edit ${esc(n)}"`)}
        ${!localTeam&&activeTeam===n?button('stop','Stop team'):''}
        ${directory.teams[n].vacant?'<small>Add a member to launch</small>':localTeam?(activeTeam===n?'<span class="tag">Running here</span>':''):button('launch',activeTeam===n?'Open running team':activeTeam?'Switch team':'Launch','',`data-index="${i}"`)}</div></div>`).join('')}`;
  }

  function finish() {
    const count=new Set([...preview.map(p=>p.workspace),...(imported?.workspaces||[]).map(s=>s.workspace)]).size;
    return `<div class="center"><div class="check">✓</div><h2>${esc(team)} is ready</h2>
      <p>${rows.length} member${rows.length===1?'':'s'} · ${count} workspace${count===1?'':'s'} · No project required</p>
      <div class="tools">${button('projects','Open project')}${localTeam?button('manage','Open team controls','primary'):button('launch',activeTeam&&activeTeam!==team.trim()?'Switch team':'Launch without project','primary')}</div><small title="${esc(path)}">Saved to config/teams/${esc(team.trim())}/start.jsonc</small></div>`;
  }

  function render() {
    const editing = page>=0 && page<4;
    dialog.innerHTML=`<div class="wrap"><div class="row"><h1 id="team-heading">${page<0?'Teams':editingName?'Edit '+esc(editingName):'Build a team'}</h1>
      ${activeTeam?`<span class="tag">${esc(activeTeam)} active</span>`:'<small>No active team</small>'}</div>
      ${page<0?'':`<nav aria-label="Team setup">${steps.map((s,i)=>`<button data-do="step" data-index="${i}" class="${i===page?'selected':i<page?'done':''}" ${i===page||(!editingName&&i>page)||!editing?'disabled':''}><i>${i<page?'✓':i+1}</i>${s}</button>`).join('<hr>')}</nav>`}
      <main><article>${page<0?list():[roster,reporting,instructions,layout,finish][page]()}<div role="alert" tabindex="-1"></div></article>
      <footer>${button('cancel',editing?'Cancel':'Done','quiet')}<div class="grow"></div>
      ${editing?button('draft','Save draft','quiet')+(page?button('back','Back'):'')+button('next',['Next →','Next →','Approve & continue →','Save team'][page],'primary'):''}</footer></main></div>`;
    dialog.querySelectorAll('.seat').forEach(el=>{
      const {x,y,w,h}=preview[el.dataset.index].rect;
      el.style.gridArea=`${y+1} / ${x+1} / span ${h} / span ${w}`;
    });
    const details=find('details');
    if(details) details.ontoggle=async()=>{
      if(!details.open)return;
      try {
        const result=await request('/preview',candidate());
        details.querySelector('pre').textContent=result.members.find(p=>p.name===rows[tab].name).text;
      } catch(error){problem(error.message);}
    };
  }

  function resetSeats() {
    seats=ordered();swap=null;manual=false;
    rows.forEach(r=>delete r.position);
  }
  function clearHistory(){history.length=chartHistory.length=0;swap=null;}
  function setChart(next,i,parent) {
    const parents=indices().map(manager);
    if(i!==undefined && branch(i).includes(parent)){problem('A manager cannot report to a member of their own group.');return;}
    if(leader===-2 && next!==-2 && !confirm(next===-1?'Everyone will report to you. Continue?':
      'Everyone except '+rows[next].name+' will report to '+rows[next].name+'. Continue?')){render();return;}
    chartHistory.push({leader,parents});
    rows.forEach((r,j)=>r.manager=j===i?parent:parents[j]);
    leader=next;
    if(!manual){resetSeats();history.length=0;}
    dirty=true;render();
  }
  function fillSeat(row){
    const spaces=new Set(rows.map(r=>r.position?.workspace).filter(Boolean));
    for(const workspace of spaces){
      for(let y=0;y<=9;y++)for(let x=0;x<=9;x++){
        const rect={workspace,x,y,w:3,h:3};
        if(!rows.some(r=>r.position?.workspace===workspace && intersects(rect,r.position))){
          row.position=rect;return;
        }
      }
    }
    let n=1;
    while(spaces.has('AI '+n))n++;
    row.position={workspace:'AI '+n,x:0,y:0,w:12,h:12};
  }
  function append(row, refresh=true) {
    if(rows.length===1&&!rows[0].name&&!rows[0].title)rows=[];
    if(imported && !rows.length){
      const workspace=imported.workspaces.find(s=>!imported.shells.some(p=>p.position.workspace===s.workspace));
      if(workspace)row.position={workspace:workspace.workspace,x:0,y:0,w:12,h:12};
      else fillSeat(row);
    } else if(rows.some(r=>r.position))fillSeat(row);
    rows.push(row);clearHistory();
    if(imported)seats=indices();else if(manual && seats.length)seats.push(rows.length-1);else seats=[]; dirty=true; if(!refresh)return; render();
    find(`[data-row="${rows.length-1}"] input:not(:disabled)`)?.focus();
  }
  function close() {
    if(!dirty || confirm('Discard unsaved team changes?'))dialog.close();
  }
  dialog.addEventListener('cancel',e=>{e.preventDefault();if(!dialog.inert)close();});
  dialog.addEventListener('close',()=>dialog.remove());
  dialog.addEventListener('keydown',e=>{
    e.stopPropagation();
    if(!imported&&e.key==='Enter'&&e.target.closest('tr')&&e.target.tagName==='INPUT'){e.preventDefault();append(blank());}
  });
  dialog.addEventListener('paste',e=>{
    if(imported || e.target.dataset.field!=='name' || e.target.disabled)return;
    const text=e.clipboardData.getData('text/plain').replace(/\r/g,'').replace(/\n+$/,'');
    if(!/[\n\t]/.test(text))return;
    e.preventDefault();
    const index=Number(e.target.closest('tr').dataset.row);
    if(rows[index].name || rows[index].title || rows[index].model || rows[index].effort)
      return problem('Add a blank row before pasting multiple members.');
    const lines=text.split('\n');
    if(rows.length-1+lines.length>32)return problem('A team can have up to 32 members.');
    const incoming=[];
    for(const line of lines){
      const [name,provider,model='',effort='',title='',...extra]=line.split('\t');
      const ai=provider?.toLowerCase()||'codex';
      if(!name || name!==name.trim() || extra.length || !Object.hasOwn(providers,ai) ||
          (effort && (ai==='agy'||!['low','medium','high',ai==='claude'?'max':'xhigh'].includes(effort))))
        return problem(`Check pasted row ${incoming.length+1}. Use Name, AI, Model, Effort and Job title, separated by tabs.`);
      incoming.push({...blank(name,ai,title),model,effort});
    }
    Object.assign(rows[index],incoming.shift());
    for(const row of incoming)append(row,false);
    dirty=true;render();
    find(`[data-row="${index}"] [data-field="title"]`).focus();
  });
  dialog.addEventListener('input',e=>{
    const key=e.target.dataset.field, value=e.target.value, tr=e.target.closest('tr');
    if(!key)return;
    dirty=true;
    if(tr){
      const row=rows[tr.dataset.row];
      if(key==='status'){row.status=value;return;}
      if(key==='ai'&&row.ai!==value){
        if((row.model||row.effort)&&!confirm('Clear model and effort overrides for the new provider?')){render();return;}
        row.model='';row.effort='';row.ai=value;render();
      } else row[key]=value;
    } else if(key==='team')team=value;
    else if(key==='leader')setChart(Number(value));
    else if(key==='parent')setChart(-2,Number(e.target.dataset.index),Number(value));
    else if(key==='template'){
      if(agreement===agreements[template]||confirm('Replace the edited shared agreement?')){
        template=value;agreement=agreements[value];tab=-1;
      }
      render();
    } else if(key==='instructions'){
      if(tab<0)agreement=value;else rows[tab].instructions=value;
      find('details')?.removeAttribute('open');
    }
  });

  async function refreshPreview() {
    preview=(await post('/preview',candidate())).members;
  }
  let dragging=null;
  dialog.addEventListener('dragstart',e=>{
    const item=e.target.closest('[draggable=true]');
    if(!item)return;
    dragging=Number(item.dataset.drop);
    e.dataTransfer.setData('text/plain',String(dragging));
    e.dataTransfer.effectAllowed='move';
  });
  dialog.addEventListener('dragover',e=>{
    const item=e.target.closest('[data-drop]');
    if(dragging===null||!item)return;
    e.preventDefault();
    find('.target')?.classList.remove('target');
    item.classList.add('target');
  });
  dialog.addEventListener('dragend',()=>{dragging=null;find('.target')?.classList.remove('target');});
  dialog.addEventListener('drop',e=>{
    const item=e.target.closest('[data-drop]');
    if(dragging===null||!item)return;
    e.preventDefault();
    const source=dragging;
    dragging=null;item.classList.remove('target');
    if(page===1)setChart(-2,source,Number(item.dataset.drop));
    if(page===3){swap=source;item.click();}
  });
  dialog.addEventListener('click',async e=>{
    const control=e.target.closest('[data-do]');
    if(!control||dialog.inert)return;
    const action=control.dataset.do, i=Number(control.dataset.index);
    try {
      if(action==='cancel')return close();
      if(action==='agents'){
        if(await showAgents(dialog,request,{directory,revision,activeTeam},owners,esc)){
          dialog.close();dialog.remove();await openTeams(transport,false);
        }
        return;
      }
      if(action==='new')page=0;
      if(action==='import'){
        if(dirty&&!confirm('Replace your unsaved roster with an imported copy?'))return;
        const picked=await pickLayout(dialog,request,directory,esc);
        if(!picked)return;
        ({team,rows,imported,receipt}=picked);
        seats=indices();page=0;leader=-1;tab=-1;manual=true;dirty=true;clearHistory();
        template=Object.keys(agreements)[0];agreement=agreements[template];
      }
      if(action==='edit'){
        team=editingName=saved[i];
        const original=directory.teams[team], names=Object.keys(original.members);
        imported=original.imported??null;
        const order=original.order||names;
        seats=order.map(n=>names.indexOf(n));
        agreement=original.agreement??'';
        template=Object.keys(agreements).find(t=>agreements[t]===agreement)||'Blank';
        rows=names.map(name=>{
          const m=original.members[name], agent=directory.agents[name];
          return {...blank(name,agent.ai,m.jobTitle),existing:true,status:agent.status||'active',model:agent.model||'',effort:agent.effort||'',
            manager:names.indexOf(m.reportsTo),instructions:m.instructions??'',position:original.positions?.[name],
            id:original.paneIds?.[name]??'member-'+(order.indexOf(name)+1)};
        });
        leader=-2;
        const roots=children(-1);
        if(roots.length===rows.length)leader=-1;
        else if(roots.length===1&&children(roots[0]).length===rows.length-1)leader=roots[0];
        rows.forEach((r,j)=>{
          const text=r.instructions;
          delete r.instructions;
          if(text!==responsibilities(j))r.instructions=text;
        });
        manual=true;page=0;
      }
      if(action==='resume'){
        if(draft.editingName && revision!==draft.revision)throw new Error('This team changed since the draft. Open the saved team to review it.');
        ({rows,team,leader,seats,agreement,template,editingName=null,manual=false,imported=null,receipt=null}=draft);page=0;resumed=true;
        for(const row of rows.filter(r=>r.existing)){
          const agent=directory.agents[row.name];
          if(!editingName||!agent||agent.status==='retired')row.existing=false;
        }
      }
      if(action==='draft'){
        if(draft&&!resumed&&!confirm('Replace the previously saved draft?'))return;
        localStorage.setItem(draftKey,JSON.stringify({revision,rows,team,leader,seats,agreement,template,editingName,manual,imported,receipt}));
        dirty=false;dialog.close();return;
      }
      if(action==='refresh')Object.assign(detected,await request('/providers'));
      if(action==='copy'){
        const {ai,title,model,effort}=rows[Number(control.closest('tr').dataset.row)];
        return append({...blank('',ai,title),model,effort});
      }
      if(action==='add')return append(blank());
      if(action==='trio'){
        if(rows.some(r=>r.name||r.title)&&!confirm('Replace the current roster with Trio?'))return;
        rows=[blank('Claude','claude','Reviewer'),blank('Agy','agy','Artist'),blank('Codex','codex','Architect')];
        team=team||'Trio';leader=-1;seats=[];dirty=true;manual=false;clearHistory();
        const taken=rows.find(r=>owner(r.name));
        if(taken){render();problem(assigned(taken.name));return;}
      }
      if(action==='remove'){
        const removed=Number(control.closest('tr').dataset.row);
        const directs=children(removed);
        const notice=[rows[removed].existing?'Removing '+rows[removed].name+' keeps the name reserved. This agent cannot join another team.':'',
          directs.length?'Direct reports will move under You.':''].filter(Boolean);
        if(notice.length && !confirm([...notice,'Remove member?'].join('\n')))return;
        rows.splice(removed,1);
        const reindex=j=>j===removed?-1:j>removed?j-1:j;
        rows.forEach(r=>r.manager=reindex(r.manager??-1));
        seats=seats.filter(j=>j!==removed).map(reindex);
        clearHistory();
        if(leader===removed)leader=-1;
        else if(leader>removed)leader--;
        if(!rows.length)rows.push(blank());
        if(!manual)seats=[];
        tab=-1;dirty=true;
      }
      if(action==='flat')return setChart(-1);
      if(action==='undoChart'){
        const previous=chartHistory.pop();
        leader=previous.leader;
        rows.forEach((r,j)=>r.manager=previous.parents[j]);
        if(!manual)resetSeats();
        dirty=true;
      }
      if(action==='write')return draftSection();
      if(action==='member')tab=i;
      if(action==='step'||action==='back'){
        if(i>page){if(!seats.length)resetSeats();await refreshPreview();}
        page=action==='step'?i:page-1;swap=null;tab=-1;
      }
      if(['reset','undo','place','swap','balanced','hierarchy','groups'].includes(action))await arrange(action,i);
      if(action==='next'){
        if(page<3){
          if(!seats.length)resetSeats();
          await refreshPreview();
          tab=-1;swap=null;
        }else{
          const payload=candidate();
          if(editingName){
            const summary=await post('/edit',payload);
            if(summary.affectedTeams.length && !confirm(['Save changes to '+team+'?',
              ...Object.entries(summary.availability||{}).map(([member,status])=>member+(status==='active'?' will return to work.':' will go on leave.')),
              ...summary.files,
              summary.restart?'Restart the active team to apply changes.':''].join('\n')))return;
            payload.confirm=summary;
          }
          const result=await post(editingName?'/edit':'/create',payload);
          path=result.path;dirty=false;
          if(resumed)try {localStorage.removeItem(draftKey);} catch { /* storage is optional */ }
        }
        page++;
      }
      if(['launch','stop','manage','projects'].includes(action)){
        const name=action==='stop'?null:page===4?team.trim():saved[i];
        let project;
        if(action==='projects'){
          const choice=await chooseProject(dialog,request,name,localTeam,esc);
          if(choice.changed && page<0){
            const latest=await request('');
            if(JSON.stringify(latest.directory.teams)!==JSON.stringify(directory.teams) ||
               JSON.stringify(latest.directory.agents)!==JSON.stringify(directory.agents)){
              dialog.close();dialog.remove();await openTeams(transport,false);return;
            }
            ({revision,directory,activeTeam}=latest);
          }
          if(!choice.launch)return;
          project=choice.project;
        }
        const changing=action!=='manage' && activeTeam && name!==activeTeam;
        const payload=changing?await reviewStop(name,project):{name,project};
        if(!payload)return;
        const target=action==='stop'?null:window.open('about:blank','_blank');
        try {
          const route=changing?'/transition':action==='manage'?'/manager':'/launch';
          const {port}=await post(route,payload);
          if(action==='stop'){activeTeam=null;render();return;}
          const url=`http://127.0.0.1:${port}/${action==='manage'?'#teams':''}`;
          if(target){target.opener=null;target.location.replace(url);dialog.close();}
          else location.assign(url);
        }catch(error){
          target?.close();
          if(changing){activeTeam=(await request('')).activeTeam;render();}
          throw error;
        }
        return;
      }
      render();
      if(action==='resume'&&draft.revision!==revision)problem('The directory changed since this draft. Review the roster before continuing.');
      if(action==='swap')dialog.querySelectorAll('.seat')[i]?.focus();
    }catch(error){problem(error.message);}
  });
  document.body.append(dialog);
  render();
  dialog.showModal();
}
