import {aiName} from './team-choices.js';
import { showPanel } from './dialogs/modal.js';

// Inspection is local. Return the reviewed copy to the wizard without saving.
export async function pickLayout(dialog, request, directory, esc, detected) {
  const sources=await request('/layouts');
  if(!sources.length)throw new Error('No layouts found. Choose a folder with start.jsonc and config.jsonc under config or config/layouts.');
  const panel=document.createElement('dialog');
  panel.className='writing importing';
  panel.setAttribute('aria-label','Import layout');
  panel.innerHTML=`<div class="row"><h2>Import layout</h2>
    <select aria-label="Source layout"><option value="">Select a layout…</option>
    ${sources.map(path=>`<option>${esc(path)}</option>`).join('')}</select></div>
    <p>Create a separate team. The original files stay where they are.</p>
    <div class="review"></div><div role="alert"></div>
    <div class="tools"><button class="quiet">Cancel</button><div class="grow"></div>
    <button class="primary" disabled>Continue to members →</button></div>`;
  const get=selector=>panel.querySelector(selector);
  const picker=get('select'), review=get('.review'), next=get('.primary'), error=get('[role=alert]');
  let snapshot, result;
  const key=s=>s.normalize('NFKC').toLowerCase();
  const taken=new Set(Object.keys(directory.agents).map(key));
  const owners=new Map(Object.entries(directory.teams).flatMap(([team,definition])=>
    Object.keys(definition.members).map(name=>[key(name),team])));
  const existing=Object.keys(directory.teams).map(key);
  const inputs=()=>[...panel.querySelectorAll('input[data-name]')];
  function validate(){
    const used=new Set(taken);
    let count=0;
    for(const field of inputs()){
      const name=key(field.value);
      const invalid=!name||used.has(name)||/\s/.test(name);
      field.setAttribute('aria-invalid',String(invalid));
      field.closest('tr').querySelector('small').textContent=invalid
        ? (owners.has(name)?'In '+owners.get(name):'Choose a new name'):'';
      if(invalid)count++;
      used.add(name);
    }
    get('.conflicts').textContent=count?(count===1?'1 name needs attention':count+' names need attention'):'No name conflicts';
    next.disabled=!!count;
  }
  picker.onchange=async()=>{
    review.replaceChildren();error.textContent='';next.disabled=true;
    if(!picker.value)return;
    picker.disabled=true;
    try{
      snapshot=await request('/import-preview',{source:picker.value});
      if(!panel.open)return;
      const {team,agents,startup}=snapshot;
      const {workspaces,shells,panes,settings}=team.imported;
      const names=Object.keys(team.members);
      const duplicates=names.filter(n=>taken.has(key(n)));
      const display=[...duplicates,...names.filter(n=>!taken.has(key(n)))];
      const codexFlags=Object.values(panes).some(p=>p.type==='codex_leader'||p.type==='codex_worker');
      review.innerHTML=`<div class="row"><b>${names.length} members · ${shells.length} consoles · ${workspaces.length} workspaces</b>
        <b class="conflicts"></b></div>
        <p>Reporting starts flat. Review managers and instructions in the next steps.</p>
        ${startup?'<p class="notice">This copy skips the original startup script. Review the new team instructions before launching.</p>':''}
        ${codexFlags?'<p class="notice">Imported Codex leaders and workers retain <code>--approve-for-me</code> at launch.</p>':''}
        <details><summary>Console panes, settings and startup arguments</summary>
        <pre>${esc(shells.map(s=>s.position.workspace+' · '+s.name+' · '+s.template).join('\n'))}
${codexFlags?'Codex leader and worker flags · --no-daemon --approve-for-me --add-dir (agent scratch folder)':''}
${esc(JSON.stringify(settings,null,2))}</pre></details>
        ${duplicates.length?`<div class="tools hint"><label>Prefix for taken names<input placeholder="e.g. Beta-" maxlength="32"></label>
        <button class="prefix">Preview names</button></div>`:''}
        <div class="scroll"><table><thead><tr><th>Pane · Workspace</th><th>New agent name</th><th>Job title</th><th>AI</th><th>Model</th><th>Effort</th></tr></thead>
        <tbody>${display.map(name=>{
          const agent=agents[name], binding=panes[team.paneIds[name]];
          return `<tr><td>${esc(binding.id)} · ${esc(team.positions[name].workspace)}
            ${binding.readyAfter.length?`<div>Waits for ${esc(binding.readyAfter.join(', '))}</div>`:''}</td>
            <td><input aria-label="New name for ${esc(name)}" maxlength="80" data-name="${esc(name)}" value="${esc(name)}"><small></small></td>
            <td>${esc(team.members[name].jobTitle)}</td><td>${esc(aiName(agent.ai))}</td><td>${esc(agent.model||detected.defaults?.[agent.ai]?.model||'CLI default')}</td>
            <td>${esc(agent.effort||detected.defaults?.[agent.ai]?.effort||'Default')}</td></tr>`;
        }).join('')}</tbody></table></div>`;
      if(duplicates.length)get('.prefix').onclick=()=>{
        for(const field of inputs())if(duplicates.includes(field.dataset.name))field.value=get('label input').value+field.dataset.name;
        validate();
      };
      validate();
    }catch(err){error.textContent=err.message;}
    finally{picker.disabled=false;}
  };
  panel.oninput=e=>{e.stopPropagation();if(e.target.hasAttribute('data-name'))validate();};
  panel.onkeydown=e=>e.stopPropagation();
  panel.onclick=e=>e.stopPropagation();
  get('.quiet').onclick=()=>panel.close();
  next.onclick=()=>{
    const {team,agents,name,source,revision}=snapshot;
    const renames=new Map(inputs().map(field=>[field.dataset.name,field.value]));
    const rows=Object.keys(team.members).map(original=>{
      return {model:'',effort:'',...agents[original],name:renames.get(original),title:team.members[original].jobTitle,
        id:team.paneIds[original],position:team.positions[original]};
    });
    result={rows,team:existing.includes(key(name))?name+' copy':name,imported:team.imported,receipt:{source,revision}};
    panel.close();
  };
  await showPanel(dialog, panel);
  return result;
}
