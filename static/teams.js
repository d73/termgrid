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
  const {directory, revision, activeTeam} = snapshot;
  const saved = Object.keys(directory.teams);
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
  let page = build || (!saved.length && !draft) ? 0 : -1;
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
    if (saved.some(n => n.toLowerCase() === name.toLowerCase())) throw new Error('Choose a unique team name.');
    const next = structuredClone(directory);
    const members = Object.create(null);
    for (const [i, row] of rows.entries()) {
      if (!row.name || !row.title.trim()) throw new Error(`Enter a name and job title for member ${i + 1}.`);
      if (!/^[A-Za-z][A-Za-z0-9_-]*$/.test(row.title.trim()) || /^(rules|worker[1-8])$/i.test(row.title.trim())) {
        throw new Error(`Check the job title for ${row.name}. Use a role like Reviewer or Team_Lead. Rules and Worker1–Worker8 are reserved.`);
      }
      if (Object.hasOwn(members, row.name)) throw new Error(`${row.name} is already on this team.`);
      if (!row.existing) {
        const existing = Object.keys(directory.agents).find(n => n.toLowerCase() === row.name.toLowerCase());
        if (existing) throw new Error(`${existing} is already in the directory. Choose Add existing.`);
        const settings = {ai: row.ai};
        if (row.model.trim()) settings.model = row.model.trim();
        if (row.effort) settings.effort = row.effort;
        next.agents = {...next.agents, [row.name]: settings};
      }
      members[row.name] = {jobTitle: row.title.trim(), reportsTo: leader < 0 || i === leader ? null : rows[leader].name,
        instructions: responsibilities(i)};
    }
    const order = (seats.length ? seats : rows.map((_, i) => i)).map(i => rows[i].name);
    next.teams = {...next.teams, [name]: {members, order, agreement}};
    return {name, directory: next, revision};
  }

  function responsibilities(i) {
    const row = rows[i];
    return row.instructions ?? (i === leader
      ? 'Coordinate requests, assign work, review results and report completion to the human manager.'
      : `Carry out the work of the ${row.title} on ${team.trim()}. Confirm scope, report blockers and hand off results to ${leader < 0 ? 'the human manager' : rows[leader].name}.`);
  }

  function roster() {
    const available = Object.keys(directory.agents).filter(n => directory.agents[n].status !== 'retired'
      && !rows.some(row => row.existing && row.name === n));
    const shared = rows.filter(r => r.existing).map(r => {
      const teams = saved.filter(n => Object.hasOwn(directory.teams[n].members, r.name));
      return teams.length ? `<p><b>${esc(r.name)} also belongs to ${esc(teams.join(', '))}.</b> AI settings are shared. The job title applies here only.</p>` : '';
    }).join('');
    return `<div class="row"><div><h2>Who’s on the team?</h2><p>Add a new agent or choose someone from your directory.</p></div>
      <label>Team name<input data-field="team" value="${esc(team)}" placeholder="Team name" maxlength="80"></label></div>
      <div class="scroll"><table><thead><tr><th>Name</th><th>AI</th><th>Model</th><th>Effort</th><th>Job title</th><th></th></tr></thead><tbody>
      ${rows.map((r, i) => {
        const lock = r.existing ? 'disabled' : '';
        const field = (key, text) => `data-field="${key}" aria-label="${text} ${i + 1}"`;
        return `<tr data-row="${i}"><td><input ${field('name','Name')} ${lock} value="${esc(r.name)}" maxlength="80" placeholder="Name">
          ${r.existing ? `<small>${directory.agents[r.name].status === 'on_leave' ? 'On Leave' : 'Directory'}</small>` : ''}</td>
          <td><div class="person">${icon(r.ai)}<select ${field('ai','AI')} ${lock}>${Object.entries(providers).map(([k,v])=>option(k,v,r.ai)).join('')}</select></div></td>
          <td><input ${field('model','Model')} ${lock} value="${esc(r.model)}" placeholder="Provider default"></td>
          <td><select ${field('effort','Effort')} ${lock || (r.ai === 'agy' ? 'disabled title="Effort unavailable for Agy"' : '')}>
          ${['','low','medium','high',r.ai === 'claude' ? 'max' : 'xhigh'].map(e=>option(e,e || 'Default',r.effort)).join('')}</select></td>
          <td><input ${field('title','Job title')} value="${esc(r.title)}" placeholder="Job title"></td>
          <td>${button('remove','×','quiet',`aria-label="Remove member ${i+1}"`)}</td></tr>`;
      }).join('')}</tbody></table></div>
      <div class="tools">${button('add','＋ Add agent')}<select aria-label="Add existing" data-field="existing" ${available.length?'':'disabled'}>
        <option value="">Add existing</option>${available.map(n=>option(n,n,'')).join('')}</select>
        ${button('trio','Use Trio preset','quiet')}<div class="grow"></div><small>${rows.length} members</small></div>
      <div class="hint">${shared} ${Object.entries(providers).map(([key,label])=>label+' '+(detected[key]?'detected':'missing')).join(' · ')}
      ${button('refresh','Refresh','quiet')}<p>Use a single role name such as Reviewer or Team_Lead. Leave model blank for provider defaults.</p></div>`;
  }

  function reporting() {
    const node = r => `<div class="node">${icon(r.ai)}<div><b>${esc(r.name)}</b><small>${esc(r.title)}</small></div></div>`;
    return `<div class="row"><div><h2>Who reports to whom?</h2><p>Choose a lead or have everyone report to you.</p></div>
      <select data-field="leader" aria-label="Reporting structure">${option(-1,'Flat team',leader)}
      ${rows.map((r,i)=>option(i,'Single leader · '+r.name,leader)).join('')}</select></div>
      <div class="chart"><div class="you">You</div><div class="stem"></div>
      ${leader<0?'':node(rows[leader]) + (rows.length>1?'<div class="stem"></div>':'')}
      <div class="leaf">${rows.filter((_,i)=>i!==leader).map(r=>`<div><div class="stem"></div>${node(r)}</div>`).join('')}</div></div>
      <p>Reporting guides instructions and suggested seating. Permissions stay the same.</p>`;
  }

  function instructions() {
    const member = rows[tab];
    const file = preview.find(p=>p.name===member?.name);
    return `<div class="row"><div><h2>How should ${esc(team)} work together?</h2><p>Review the shared agreement and each member’s responsibilities.</p></div>
      <select aria-label="Local agreement template" data-field="template">${Object.keys(agreements).map(t=>option(t,t,template)).join('')}</select></div>
      <div class="split"><aside>${[-1,...rows.keys()].map(i=>button('member',i<0?'Team agreement':rows[i].name,i===tab?'on':'',`data-index="${i}"`)).join('')}</aside>
      <div><h3>${member?esc(member.name+' · '+member.title):esc(template)}</h3>
      <textarea data-field="instructions" aria-label="Instructions">${esc(member?responsibilities(tab):agreement)}</textarea>
      ${file?`<details><summary>Preview ${file.destination}</summary><pre></pre></details>`:'<small>Local template · No AI requests</small>'}</div></div>`;
  }

  function layout() {
    return `<div class="row"><div><h2>Arrange terminals</h2><p>Select two panes to swap seats. Reporting stays the same.</p></div>
      ${button('reset','Reset layout')}</div><div class="hint"><b>AI</b> &nbsp; / &nbsp; ${preview.length} terminals</div>
      <div class="seats">${preview.map((p,i)=>{
        const r=rows.find(row=>row.name===p.name);
        return `<button class="seat" data-do="swap" data-index="${i}" aria-pressed="${swap===i}">
        <span class="row"><span class="person">${icon(r.ai)}<b>${esc(p.name)}</b><small>${esc(r.title)}</small></span>⠿</span>
        <code><strong>❯</strong> ${providers[r.ai]} &nbsp;▏</code></button>`;
      }).join('')}</div>`;
  }

  function list() {
    return `<div class="row"><h2>Saved teams</h2>${button('new','New team','primary')}</div>
      ${draft ? button('resume','Resume draft') : ''}
      ${saved.map((n,i)=>`<div class="row summary"><div><b>${esc(n)}</b><p>${Object.keys(directory.teams[n].members).length} members</p></div>
        ${button('launch',activeTeam===n?'Open running team':'Launch','',`data-index="${i}"`)}</div>`).join('')}`;
  }

  function finish() {
    return `<div class="center"><div class="check">✓</div><h2>${esc(team)} is ready</h2>
      <p>${rows.length} members · 1 workspace · No project required</p>
      ${button('launch','Launch without project','primary')}<small title="${esc(path)}">Saved to config/teams/${esc(team.trim())}/start.jsonc</small></div>`;
  }

  function render() {
    const editing = page>=0 && page<4;
    dialog.innerHTML=`<div class="wrap"><div class="row"><h1 id="team-heading">${page<0?'Teams':'Build a team'}</h1>
      ${activeTeam?`<span class="tag">${esc(activeTeam)} active</span>`:'<small>No active team</small>'}</div>
      ${page<0?'':`<nav aria-label="Team setup">${steps.map((s,i)=>`<button data-do="step" data-index="${i}" class="${i===page?'selected':i<page?'done':''}" ${i>=page||!editing?'disabled':''}><i>${i<page?'✓':i+1}</i>${s}</button>`).join('<hr>')}</nav>`}
      <main><article>${page<0?list():[roster,reporting,instructions,layout,finish][page]()}<div role="alert" tabindex="-1"></div></article>
      <footer>${button('cancel',editing?'Cancel':'Done','quiet')}<div class="grow"></div>
      ${editing?button('draft','Save draft','quiet')+(page?button('back','Back'):'')+button('next',['Next →','Next →','Approve & continue →','Save team'][page],'primary'):''}</footer></main></div>`;
    dialog.querySelectorAll('.seat').forEach((el,i)=>{
      const {x,y,w,h}=preview[i].rect;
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
    seats=rows.map((_,i)=>i).filter(i=>i!==leader);
    if(leader>=0)seats.unshift(leader);
    swap=null;
  }
  function append(row) {
    if(rows.length===1&&!rows[0].name&&!rows[0].title)rows=[];
    rows.push(row); seats=[]; dirty=true; render();
    find(`[data-row="${rows.length-1}"] input:not(:disabled)`)?.focus();
  }
  function close() {
    if(!dirty || confirm('Discard unsaved team changes?'))dialog.close();
  }
  dialog.addEventListener('cancel',e=>{e.preventDefault();if(!dialog.inert)close();});
  dialog.addEventListener('close',()=>dialog.remove());
  dialog.addEventListener('keydown',e=>{
    e.stopPropagation();
    if(e.key==='Enter'&&e.target.closest('tr')&&e.target.tagName==='INPUT'){e.preventDefault();append(blank());}
  });
  dialog.addEventListener('input',e=>{
    const key=e.target.dataset.field, value=e.target.value, tr=e.target.closest('tr');
    if(!key)return;
    dirty=true;
    if(tr){
      const row=rows[tr.dataset.row];
      if(key==='ai'&&row.ai!==value){
        if((row.model||row.effort)&&!confirm('Clear model and effort overrides for the new provider?')){render();return;}
        row.model='';row.effort='';row.ai=value;render();
      } else row[key]=value;
    } else if(key==='team')team=value;
    else if(key==='existing'&&value){
      const agent=directory.agents[value];
      const match=rows.findIndex(row=>row.name.toLowerCase()===value.toLowerCase());
      const row={...blank(value,agent.ai),model:agent.model||'',effort:agent.effort||'',existing:true};
      if(match<0)append(row);
      else {rows[match]={...row,title:rows[match].title};render();}
    } else if(key==='leader'){leader=Number(value);resetSeats();render();}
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
  dialog.addEventListener('click',async e=>{
    const control=e.target.closest('[data-do]');
    if(!control||dialog.inert)return;
    const action=control.dataset.do, i=Number(control.dataset.index);
    try {
      if(action==='cancel')return close();
      if(action==='new')page=0;
      if(action==='resume'){
        ({rows,team,leader,seats,agreement,template}=draft);page=0;resumed=true;
        for(const row of rows.filter(r=>r.existing)){
          const agent=directory.agents[row.name];
          if(!agent||agent.status==='retired')row.existing=false;
          else Object.assign(row,{ai:agent.ai,model:agent.model||'',effort:agent.effort||''});
        }
      }
      if(action==='draft'){
        if(draft&&!resumed&&!confirm('Replace the previously saved draft?'))return;
        localStorage.setItem(draftKey,JSON.stringify({revision,rows,team,leader,seats,agreement,template}));
        dirty=false;dialog.close();return;
      }
      if(action==='refresh')Object.assign(detected,await request('/providers'));
      if(action==='add')return append(blank());
      if(action==='trio'){
        if(rows.some(r=>r.name||r.title)&&!confirm('Replace the current roster with Trio?'))return;
        rows=[blank('Claude','claude','Reviewer'),blank('Agy','agy','Artist'),blank('Codex','codex','Architect')];
        team=team||'Trio';leader=-1;seats=[];dirty=true;
      }
      if(action==='remove'){
        const removed=Number(control.closest('tr').dataset.row);
        rows.splice(removed,1);
        if(leader===removed)leader=-1;
        else if(leader>removed)leader--;
        if(!rows.length)rows.push(blank());
        seats=[];tab=-1;dirty=true;
      }
      if(action==='member')tab=i;
      if(action==='step'||action==='back')page=action==='step'?i:page-1;
      if(action==='reset'){resetSeats();await refreshPreview();dirty=true;}
      if(action==='swap'){
        if(swap===null)swap=i;
        else{
          const index=k=>seats.findIndex(j=>rows[j].name===preview[k].name);
          const a=index(swap), b=index(i);
          [seats[a],seats[b]]=[seats[b],seats[a]];
          swap=null;dirty=true;await refreshPreview();
        }
      }
      if(action==='next'){
        if(page<3){
          if(!seats.length)resetSeats();
          await refreshPreview();
          tab=-1;swap=null;
        }else{
          const result=await post('/create',candidate());
          path=result.path;dirty=false;
          if(resumed)try {localStorage.removeItem(draftKey);} catch { /* storage is optional */ }
        }
        page++;
      }
      if(action==='launch'){
        const name=page===4?team.trim():saved[i];
        const target=window.open('about:blank','_blank');
        try {
          const {port}=await post('/launch',{name});
          const url=`http://127.0.0.1:${port}/`;
          if(target){target.opener=null;target.location.replace(url);dialog.close();}
          else location.assign(url);
        }catch(error){target?.close();throw error;}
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
