import {samples} from './team-samples.js';
import {defaults} from './suite/settings.js';
import {blank, CUSTOM, hierarchy, PAGE, agreements} from './team-model.js';
import {autoRetile} from './grid.js';
import {changeManager, editGroup, undoChart} from './team-reporting.js';
import {draftSection} from './team-instructions.js';
import {providers} from './team-ui.js';
import {available,newSettings,preferred,validModel,isGemini} from './team-choices.js';
import {drawSetup} from './team-steps.js';

export const types = [
  ['Software','Build, test, and ship software.', ...samples[0].roles],
  ['Marketing','Plan campaigns and grow your brand.', ...samples[1].roles],
  ['Social media','Create content and engage your audience.', ...samples[2].roles],
  ['Custom team','Start from scratch with your own roles.', 'Team lead','Specialist']
];
const key = name => name.normalize('NFKC').trim().toLowerCase();
const role = (type,i) => {
  const pool = types[type].slice(2);
  return pool[i] ?? pool[1+(i-1)%(pool.length-1)]+' '+(1+Math.floor((i-1)/(pool.length-1)));
};
function unique(base, taken) {
  let name=base;
  for(let n=2;taken.some(x=>key(x)===key(name));n++) name=base+' '+n;
  return name;
}
export function beginSetup(s) {
  const {type,size}=defaults();
  s.setup={step:0,version:2,ais:available(s),type,custom:'',purpose:'',size,roles:[],spaces:[],places:[],approved:{},structured:false};
  s.team='';
}
function resize(s,ai) {
  const g=s.setup, n=Number(g.size);
  if(!g.roles.length) s.rows=[];
  if(n<s.rows.length && !confirm('Remove the last '+(s.rows.length-n)+' agents and their work?')) return false;
  if(n!==s.rows.length){
    for(const row of [...s.rows,...s.groups]) if(row.manager>=n) row.manager=-1;
    s.rows.length=Math.min(s.rows.length,n);
    g.roles.length=g.places.length=s.rows.length;
    s.chartHistory=[]; s.seats=[];
    for(const id of Object.keys(g.approved)) if(+id>=n) delete g.approved[id];
  }
  const used=[...Object.keys(s.directory.agents),...s.rows.map(r=>r.name),...s.groups.map(r=>r.name)];
  while(s.rows.length<n){
    const i=s.rows.length, base=['Avery','Jordan','Sam','Morgan','Riley','Taylor','Alex','Casey'][i] || 'Agent'+(i+1);
    let name=base;
    for(let j=2;used.some(v=>key(v)===key(name));j++) name=base+j;
    used.push(name);
    s.rows.push({...blank(name,ai),...newSettings(s,ai),manager:g.structured && i ? 0 : -1});
    g.roles.push(role(g.type,i));
  }
  return true;
}
function suggest(s) {
  const g=s.setup, names=[['Engineering','Quality'],['Strategy','Campaigns'],['Content','Community'],['Operations','Delivery']][g.type];
  s.leader=CUSTOM;
  s.groups=[];
  s.rows.forEach((r,i)=>r.manager=i?0:-1);
  if(s.rows.length>=4){
    const used=s.rows.map(r=>r.name);
    s.groups=names.map((base,i)=>({id:-3-i,name:unique(base,used),manager:0}));
    s.rows.slice(1).forEach((r,i)=>r.manager=i<Math.ceil((s.rows.length-1)*.6)?-3:-4);
  }
  s.chartHistory=[]; s.seats=[]; g.structured=true;
  g.spaces=[]; g.places=[]; g.approved={};
}
function workspaces(s) {
  const g=s.setup, h=hierarchy(s);
  if(!g.spaces.length) {
    const taken=g.meetingSpace?[g.meetingSpace]:[];
    for(const base of ['Main workspace',...s.groups.map(group=>group.name)])
      g.spaces.push(unique(base,[...taken,...g.spaces]));
  }
  s.rows.forEach((r,i)=>{
    if(Number.isInteger(g.places[i]) && g.spaces[g.places[i]]!==undefined) return;
    let parent=h.manager(i);
    while(parent>=0) parent=h.manager(parent);
    const group=s.groups.findIndex(x=>x.id===parent);
    g.places[i]=g.spaces[group+1]!==undefined ? group+1 : 0;
  });
}
function position(s) {
  const g=s.setup, seen=new Set();
  s.seats=[];
  g.spaces.forEach((name,k)=>{
    const workspace=name.trim();
    if(!workspace||seen.has(key(workspace))) throw Error('Give each workspace a unique name.');
    if(g.meetingSpace && key(workspace)===key(g.meetingSpace))
      throw Error('Choose a workspace name different from the collaboration space.');
    seen.add(key(workspace));
    const ids=s.rows.map((_,i)=>i).filter(i=>g.places[i]===k);
    if(!ids.length) throw Error('Move an agent to '+workspace+' or remove the empty workspace.');
    const rects=autoRetile(Object.fromEntries(ids.map((i,y)=>[i,{x:0,y}])));
    for(const i of ids) s.rows[i].position={workspace,...rects[i]};
    s.seats.push(...ids);
  });
  if(s.seats.length!==s.rows.length) throw Error('Choose a workspace for every agent.');
}
function agreement(s) {
  const g=s.setup;
  return [g.purpose.trim(),...s.groups.map(x=>x.work?.trim()?x.name+': '+x.work.trim():''),g.agreement ?? agreements[s.template]].filter(Boolean).join('\n\n');
}
export function setupController(wizard,ui) {
  const s=wizard.state, d=ui.dialog;
  let picked=null, dragging=null, discovery;
  const redraw=()=>ui.render();
  function move(source,target,group){
    if(source===null || source===target){ picked=null;return redraw(); }
    const h=hierarchy(s);
    if(!h.node(source)|| (target!==-1&&!h.node(target))) return;
    if(group && source>=0 && target>=0){
      const name=prompt('Group name','Group '+(s.groups.length+1));
      if(name===null) return;
      editGroup(s,'createGroup',undefined,[source,target],name.trim());
    } else changeManager(s,CUSTOM,source,target);
    picked=null;redraw();
  }
  function nameProblem() {
    if(s.saved.some(name=>key(name)===key(s.team)))return 'Choose a unique team name.';
    const space=s.setup.meetingSpace?.trim() || '';
    if(space.includes('${'))return 'Choose a collaboration space name without ${.';
    if(space.length>40 || /[\p{C}\p{Z}]/u.test(space.replaceAll(' ','')))
      return 'Use up to 40 printable characters for the collaboration space.';
    return '';
  }
  function namesBlocked() {
    const g=s.setup;
    return g.step===0 && g.meetingSpace!==undefined &&
      (!s.team.trim() || !g.meetingSpace.trim() || !!nameProblem());
  }
  function change(e) {
    const el=e.target, {bind,index}=el.dataset, i=Number(index), g=s.setup;
    if(!bind||!g) return;
    s.dirty=true;
    const v=el.value;
    if(bind==='agreement'||bind==='work'){
      const picker=el.closest('.box').querySelector('[data-sample]');
      if(picker)picker.value='';
    }
    if(bind==='team'||bind==='meetingSpace'){
      if(bind==='team') s.team=v;
      else g.meetingSpace=v;
      d.querySelector('[data-op=next]').disabled=namesBlocked();
      d.querySelector('[role=alert]').textContent=nameProblem();
    }
    else if(bind==='provider'){
      g.ais=available(s).filter(ai=>ai===v?el.checked:g.ais.includes(ai));
      d.querySelector('[data-op=next]').disabled=!g.ais.length;
    }
    else if(bind==='role') g.roles[i]=v;
    else if(bind==='space'){g.spaces[i]=v;d.querySelectorAll('[data-bind=place]').forEach(select=>select.options[i].textContent=v);}
    else if(bind==='place'){g.places[i]=Number(v);redraw();}
    else if(bind==='work'){
      if(i<0) hierarchy(s).node(i).work=v; else s.rows[i].instructions=v;
      delete g.approved[i];
      const ack=el.closest('.box').querySelector('[data-op=approve]');
      ack.textContent='OK';
    }else if(['purpose','size','custom','agreement'].includes(bind)) g[bind]=v;
    else {
      const r=s.rows[i];
      if(bind==='ai'){
        if((r.model||r.effort)&&!confirm('Use the new AI’s model and effort defaults?')){el.value=r.ai;return;}
        Object.assign(r,newSettings(s,v));redraw();
      }else {r[bind]=v; if(bind==='name')el.closest('.hire').querySelector('.face').firstChild.textContent=v.trim().split(/\s+/).slice(0,2).map(t=>t[0]).join('').toUpperCase()||'?';}
    }
  }
  d.addEventListener('input',change);
  d.addEventListener('keydown',e=>{
    if(e.key!=='Enter'||e.isComposing||e.repeat||!e.target.matches('[data-bind=team],[data-bind=meetingSpace]'))return;
    e.preventDefault();
    d.querySelector('[data-op=next]')?.click();
  });
  d.addEventListener('dragstart',e=>{
    const item=e.target.closest('[data-carry]');
    if(!item)return;
    dragging=Number(item.dataset.carry);
    e.dataTransfer.setData('text/plain',String(dragging));
  });
  d.addEventListener('dragover',e=>{if(dragging!==null&&e.target.closest('[data-dest]'))e.preventDefault()});
  d.addEventListener('dragend',()=>dragging=null);
  d.addEventListener('drop',e=>{
    const dest=e.target.closest('[data-dest]');
    if(!dest||dragging===null)return;
    e.preventDefault();
    const id=Number(dest.dataset.dest), from=dragging;dragging=null;
    try{
      if(s.setup.step===8){s.setup.places[from]=id;redraw();}
      else move(from,id,dest.hasAttribute('data-pair'));
      s.dirty=true;
    }catch(err){ui.problem(err.message)}
  });
  d.addEventListener('change', async ({target})=>{
    if(!target.matches('[data-sample]') || !target.value)return;
    const i=Number(target.dataset.sample), set=samples[s.setup.type], choice=target.value;
    const field=target.closest('.box').querySelector('textarea');
    target.value='';
    if(choice==='blank'){
      field.focus();
      field.select();
      return;
    }
    try {
      let value;
      if(i===-1) value=set.agreements[choice];
      else {
        if(!set.roles.includes(choice))return;
        const file=choice.toLowerCase().replaceAll(' ','-');
        target.disabled=true;
        const response=await fetch(new URL('./team-samples/'+set.folder+'/'+file+'.md',import.meta.url));
        if(!response.ok)throw Error();
        value=(await response.text()).trim();
      }
      if(!field.isConnected)return;
      if(field.value.trim() && field.value!==value && !confirm('Replace this text with the selected sample?'))return;
      field.value=value;
      field.dispatchEvent(new Event('input',{bubbles:true}));
      target.value=choice;
      field.focus();
    } catch {
      ui.problem('Could not load the sample. Try again or write your own.');
    } finally {
      target.disabled=false;
    }
  });
  function assist(i) {
    const g=s.setup, purpose=g.step===2, shared=i===-1, group=i< -1?hierarchy(s).node(i):null;
    const current=purpose?g.purpose:shared?g.agreement:group?group.work:s.rows[i].instructions;
    const temp={...s,rows:purpose?[blank('Lead','codex','Lead')]:structuredClone(s.rows),
      groups:purpose?[]:s.groups,leader:purpose?-1:s.leader,agreement:current||'',draftTemplate:purpose?'':g.purpose,tab:purpose||shared||group?-1:i};
    draftSection(temp,{...ui,render(){
      if(purpose)g.purpose=temp.agreement;
      else if(shared)g.agreement=temp.agreement;
      else if(group)group.work=temp.agreement;
      else s.rows[i].instructions=temp.rows[i].instructions;
      delete g.approved[i]; s.dirty=true; redraw();
    }});
    const guidance=d.querySelector('.writing textarea');
    guidance.value=(purpose?'Draft a concise team purpose before hiring. Lead is a placeholder.':
      shared?'Draft a shared team agreement.':
      'Draft responsibilities for '+(group?.name||s.rows[i].name)+'.')+'\n'+(current||'');
    if(guidance.value.length>guidance.maxLength){
      guidance.value=guidance.value.slice(0,guidance.maxLength);
      d.querySelector('.writing p').textContent+=' Only the first 4,000 characters of guidance fit. Check the excerpt before sending.';
    }
  }
  async function next(){
    const g=s.setup;
    switch(g.step){
      case 0:
        s.team=s.team.trim();
        if(!s.team)throw Error('Enter a team name.');
        if(nameProblem())throw Error(nameProblem());
        if(g.meetingSpace===undefined){
          g.meetingSpace='';
          return;
        }
        g.meetingSpace=g.meetingSpace.trim();
        if(namesBlocked())throw Error('Enter a collaboration space name of up to 40 characters.');
        break;
      case 1:{
        if(g.type===3&&!g.custom.trim())throw Error('Enter the team type.');
        g.agreement??='';
        s.template=g.type===0?'Software development':'General purpose';
        break;
      }
      case 2:
        if(!g.purpose.trim())throw Error('Describe the team purpose.');
        // Overlap the CLI query with the headcount step.
        discovery=ui.request?.('/providers?refresh=true').catch(()=>null);
        break;
      case 3:{
        if(!Number.isInteger(+g.size)||+g.size<1||+g.size>32)throw Error('Enter a whole number from 1 to 32.');
        if(ui.request){
          const previous=available(s);
          const button=d.querySelector('[data-op=next]');
          const label=button.textContent;
          button.textContent='Detecting AIs…';
          d.inert=true;
          try {
            const status=await discovery ?? await ui.request('/providers?refresh=true');
            discovery=null;
            Object.assign(s.detected,status);
          }
          finally { d.inert=false;button.textContent=label; }
          g.ais=available(s).filter(ai=>g.ais.includes(ai)||!previous.includes(ai));
        }
        break;
      }
      case 4:{
        if(!g.ais.length)throw Error('Select at least one AI.');
        const affected=g.roles.length?s.rows.slice(0,+g.size).filter(r=>!g.ais.includes(r.ai)):[];
        const ai=preferred(g.ais);
        if(affected.length&&!confirm('Switch '+affected.length+' agents to '+(providers[ai]||ai)+' and reset their model and effort?'))return;
        if(!resize(s,ai))return;
        for(const r of affected)Object.assign(r,newSettings(s,ai));
        break;
      }
      case 5:
        if(s.rows.some(r=>!validModel(s.detected,r)))
          throw Error('Choose a Gemini model for each Agy agent or select another AI.');
        s.rows.forEach((r,i)=>{r.name=r.name.trim();r.title=g.roles[i].trim().replace(/\s+/g,'_');delete r.position;});
        if(!g.structured)suggest(s);
        s.seats=[];s.agreement=agreement(s);
        await wizard.refreshPreview();break;
      case 6:
        s.seats=hierarchy(s).ordered();s.agreement=agreement(s);
        await wizard.refreshPreview();break;
      case 7:
        for(const x of [...s.groups,...s.rows])if(!(x.work??x.instructions)?.trim())throw Error('Add responsibilities for '+x.name+'.');
        s.agreement=agreement(s);workspaces(s);break;
      case 8:
        position(s);s.agreement=agreement(s);
        await wizard.refreshPreview();
        s.page=PAGE.LAYOUT;
        await wizard.advance();
        delete s.setup;return;
    }
    g.step++;
  }
  async function action(op,i){
    const g=s.setup, h=hierarchy(s);
    s.dirty=true;
    switch(op){
      case 'next': await next();break;
      case 'back': g.step--;break;
      case 'go': if(i<g.step)g.step=i;break;
      case 'type':
        if(i!==g.type && Object.values(samples[g.type]?.agreements??{}).includes(g.agreement))g.agreement='';
        g.roles=g.roles.map((v,j)=>v===role(g.type,j)?role(i,j):v);
        if(i!==g.type && g.structured && confirm('Suggest new reporting lines for this team type? This replaces group work and workspace assignments.'))g.structured=false; g.type=i;break;
      case 'size':g.size=Math.max(1,Math.min(32,(+g.size||0)+i));break;
      case 'assist':return assist(i);
      case 'approve':{
        const x=h.node(i);
        if(!(x.work??x.instructions)?.trim())throw Error('Add responsibilities first.');
        g.approved[i]=true;break;
      }
      case 'fill':
        for(const x of s.groups) if(!x.work?.trim())x.work='Coordinate '+x.name+' work to achieve this outcome: '+g.purpose;
        s.rows.forEach((r,j)=>{if(!r.instructions?.trim())r.instructions=s.preview.find(p=>p.name===r.name)?.responsibilities||g.roles[j]+': '+g.purpose});
        break;
      case 'suggest':
        if(confirm('Replace reporting lines, group responsibilities and workspace assignments?'))suggest(s);
        break;
      case 'pick':if(picked!==null)return move(picked,i,true);picked=i;break;
      case 'report':return move(picked,i,false);
      case 'undo':undoChart(s);picked=null;break;
      case 'group':{
        const name=prompt('Group name');
        if(name===null)return;
        const ids=s.rows.map((r,j)=>j);
        if(ids.length<2)throw Error('A group needs at least two agents to start.');
        const choice=prompt('Choose at least two agent numbers separated by commas.\n'+ids.map(j=>(j+1)+' '+s.rows[j].name).join('\n'));
        if(choice===null)return;
        const selected=[...new Set(choice.split(',').map(n=>Number(n)-1))];
        if(!selected.every(j=>ids.includes(j)))throw Error('Choose valid agent numbers.');
        editGroup(s,'createGroup',undefined,selected,name.trim());break;
      }
      case 'rename':{
        const name=prompt('Group name',h.node(i).name);
        if(name!==null)editGroup(s,'renameGroup',i,[],name.trim());break;
      }
      case 'ungroup':if(confirm('Remove this group and keep its members?'))editGroup(s,'ungroup',i,[],'');break;
      case 'space':g.spaces.push(unique('Workspace',g.spaces));break;
      case 'remove':
        if(g.spaces.length===1)throw Error('Keep one workspace.');
        g.spaces.splice(i,1);g.places=g.places.map(j=>j===i?0:j>i?j-1:j);break;
    }
    if(['back','go','next'].includes(op)){picked=null;d.scrollTop=0;}
    redraw();
    if(op==='next'&&g.step===0){
      d.querySelector('[data-bind=meetingSpace]')?.focus();
      return;
    }
    if(op==='type'&&i===3)d.querySelector('[data-bind=custom]')?.focus();
    if(['back','go','next'].includes(op))d.querySelector('#team-heading')?.focus({preventScroll:true});
  }
  d.addEventListener('click',e=>{
    const el=e.target.closest('[data-op]');
    if(!el||d.inert)return;
    action(el.dataset.op,Number(el.dataset.index)).catch(err=>ui.problem(err.message));
  });
  return ()=>{
    const g=s.setup, options=available(s);
    if(g.step>=7)g.agreement??=agreements[s.template]??'';
    // Drafts from the seven-step guide have no provider selection.
    if(!g.ais){
      g.ais=options;
      if(g.step>=3)g.step++;
    }
    // Older drafts started at team type.
    if(!g.version){
      g.step=s.team.trim()?g.step+1:0;
      g.version=2;
    }
    g.ais=g.ais.filter(ai=>options.includes(ai));
    if(g.step>4&&s.rows.some(r=>!g.ais.includes(r.ai)))g.step=4;
    for(const row of s.rows){
      if(row.ai!=='agy')continue;
      if(row.model&&!isGemini(row.model)){row.model='';g.step=Math.min(g.step,5);}
      if(!row.model&&!isGemini(s.detected.defaults?.agy?.model))g.step=Math.min(g.step,5);
    }
    return drawSetup(s,picked,types,options,namesBlocked());
  };
}
