(()=>{
const panes=$('panes'),select=$('spaceList'),sessions=new Map(),layouts=new Map();
const centers=[[105,161],[583,283],[1062,161],[105,405],[105,283],[1062,406],[583,528],[105,528],[1062,528],[105,650],[583,650],[1062,650],[105,773],[583,773],[1062,773],[583,405]];
Object.assign(paths,{grid:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',columns:'M3 3h18v18H3zM9 3v18M15 3v18',rows:'M3 3h18v18H3zM3 9h18M3 15h18',expand:'M9 3H3v6M15 3h6v6M3 15v6h6M21 15v6h-6',restore:'M3 9h6V3M21 9h-6V3M9 21v-6H3M15 21v-6h6'});
const demo={spaces:[{id:'demo',name:'Our Overlords'}],agents:[0,2,1].map(i=>({name:names[i],role:roles[i],id:'demo'+i,space:'demo',face:i}))};
let team=demo,maximized=null;
const logs=[
[['command','git status --short'],['output',' M static/tabs.js\n M static/team-model.js'],['command','git diff --stat'],['output','static/tabs.js        | 24 ++++++++++---\nstatic/team-model.js  |  8 +++--\n2 files changed'],['stamp','10:19:08  /  Architecture'],['output','Keep the browser view mounted while the tab moves between windows.'],['command','git branch --show-current'],['output','feature/workspace-tabs']],
[['command','npm run build'],['output','Building workspace controls…\n✓ Compiled tab manager\n✓ Bundled window controls'],['command','npm test -- tabs'],['output','PASS  tabs.spec.js\n  ✓ Detach active tab\n  ✓ Reattach to original position\n  ✓ Keep terminal session connected'],['stamp','10:32:14  /  Build ready'],['output','Focus returns to the terminal after reattaching the browser view.']],
[['command','git diff -- static/tabs.js'],['output','@@ restoreWorkspace(tab)\n+  attachView(tab.view)\n+  restoreFocus(tab.id)'],['command','npx playwright test restore.spec.ts'],['output','Running 3 checks\n  ✓ Draft text retained\n  ✓ File selection retained\n  … Checking scroll position'],['stamp','10:32:20  /  Review'],['output','Comparing the conversation position before and after the tab is restored.']]
];
function line(el,type,value){
 const p=document.createElement('p');p.className=type;p.textContent=value;el.append(p);
}
function remember(){
 for(const session of sessions.values())if(session.node.isConnected&&!session.node.hidden&&session.log.clientHeight)session.top=session.log.scrollTop;
}
function create(a){
 const node=document.createElement('section');
 node.className='console';
 node.innerHTML='<div class="consoleHead od-row"><span class="avatar" aria-hidden="true"></span><div class="od-field od-fill"><strong></strong><small></small></div><span class="consoleStatus"></span><button class="zoom"></button></div><div class="log" tabindex="0" role="log"></div><div class="termInput"><label>Message<textarea rows="1" placeholder="Message agent"></textarea></label><button disabled>Send</button></div>';
 const get=q=>node.querySelector(q),log=get('.log'),box=get('textarea'),send=get('.termInput button'),zoom=get('.zoom');
 const session={node,log,box,zoom,top:0};
 line(log,'stamp',a.face!=null?'TERMGRID  /  SAMPLE SESSION':'LOCAL PREVIEW  /  NO LIVE SHELL');
 if(a.face!=null)logs[a.face].forEach(([type,t])=>line(log,type,t));
 else line(log,'output','Ready for local messages. No commands will run.');
 function submit(){
  const text=box.value.trim();if(!text)return;
  line(log,'local','You · '+new Date().toLocaleTimeString()+' · Local only\n'+text);
  box.value='';send.disabled=true;log.scrollTop=log.scrollHeight;box.focus();
 }
 box.oninput=()=>send.disabled=!box.value.trim();
 box.onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();submit()}};
 send.onclick=submit;
 zoom.onclick=()=>{remember();maximized=maximized===a.id?null:a.id;paint();zoom.focus()};
 return session;
}
const boards=new Map();
let board,drag=null;
const copy=o=>JSON.parse(JSON.stringify(o));
const make=(cls,tag='div')=>{const e=document.createElement(tag);e.className=cls;return e};
const agents=()=>team.agents.filter(a=>a.space===select.value);
const nameOf=id=>agents().find(a=>a.id===id)?.name||'Agent';
const group=ids=>({ids,w:1,sizes:ids.map(()=>1)});
function arrange(items,mode){
 const cols=mode==='rows'?1:mode==='columns'?items.length:Math.max(1,Math.min(Math.floor((panes.clientWidth-20)/312),Math.ceil(Math.sqrt(items.length+1))));
 const rows=[];
 items.forEach((g,i)=>{if(i%cols===0)rows.push({w:1,cells:[]});rows.at(-1).cells.push({...g,w:1})});
 return {mode,rows};
}
function loadBoard(list){
 const key=JSON.stringify([select.value,list.map(a=>a.id).sort()]);
 if(!boards.has(key))boards.set(key,{data:arrange(list.map(a=>group([a.id])),'grid'),history:[]});
 board=boards.get(key);
}
const cells=()=>board.data.rows.flatMap(r=>r.cells);
const holder=id=>cells().find(g=>g.ids.includes(id));
const announce=t=>$('tip').textContent=t;
function checkpoint(before){
 board.history.push(before);$('undoLayout').disabled=false;
}
function refresh(msg,id){
 paint();announce(msg);
 if(id)sessions.get(id)?.node.querySelector('.grip').focus({preventScroll:true});
}
$('undoLayout').onclick=()=>{
 if(!board.history.length)return;
 remember();maximized=null;board.data=board.history.pop();refresh('Arrangement restored');
};
function preset(mode){
 remember();maximized=null;
 const next=arrange(cells(),mode);
 if(JSON.stringify(next)!==JSON.stringify(board.data))checkpoint(copy(board.data));
 board.data=next;paint();panes.scrollTo(0,0);
}
function move(ids,target,side){
 const source=holder(ids[0]),dest=holder(target);
 if(!source||!dest||ids.includes(target)||source===dest&&side==='join')return;
 remember();checkpoint(copy(board.data));
 const rows=board.data.rows;
 for(const id of ids){
  const i=source.ids.indexOf(id);source.ids.splice(i,1);source.sizes.splice(i,1);
 }
 for(const r of rows)r.cells=r.cells.filter(c=>c.ids.length);
 board.data.rows=rows.filter(r=>r.cells.length);
 const row=board.data.rows.find(r=>r.cells.includes(dest));
 if(side==='join'){dest.ids.push(...ids);dest.sizes=dest.ids.map(()=>1)}
 else if(side==='above'||side==='below'){
  board.data.rows.splice(board.data.rows.indexOf(row)+(side==='below'?1:0),0,{w:row.w,cells:[group(ids)]});
 }else row.cells.splice(row.cells.indexOf(dest)+(side==='right'?1:0),0,{...group(ids),w:dest.w});
 board.data.mode='custom';
 refresh(side==='join'?'Grouped with '+nameOf(target):'Moved '+side+' of '+nameOf(target),ids[0]);
}
function splitOff(id){
 const other=holder(id).ids.find(x=>x!==id);
 if(other)move([id],other,'right');
}
function divider(before,after,vertical,a,b){
 const bar=make('divider '+(vertical?'horizontal':'vertical'),'button');
 bar.type='button';bar.setAttribute('role','separator');
 bar.setAttribute('aria-orientation',vertical?'horizontal':'vertical');
 bar.title='Resize · Use arrow keys';bar.setAttribute('aria-label','Resize adjoining panes');
 const axis=vertical?'clientY':'clientX',dim=vertical?'offsetHeight':'offsetWidth';
 function begin(){
  const total=a.w+b.w,one=before[dim],two=after[dim],old=copy(board.data);
  const min=e=>parseFloat(getComputedStyle(e)[vertical?'minHeight':'minWidth'])||0;
  let committed=false;
  return delta=>{
   const size=Math.max(min(before),Math.min(one+two-min(after),one+delta));
   if(!committed&&size===one)return;
   if(!committed){checkpoint(old);committed=true}
   a.w=total*size/(one+two);b.w=total-a.w;
   before.style.flexGrow=a.w;after.style.flexGrow=b.w;
   bar.setAttribute('aria-valuenow',Math.round(size*100/(one+two)));
  };
 }
 bar.setAttribute('aria-valuenow',Math.round(a.w*100/(a.w+b.w)));
 bar.onpointerdown=e=>{
  if(e.button!==0)return;
  const start=e[axis],change=begin();bar.setPointerCapture(e.pointerId);
  bar.onpointermove=m=>change(m[axis]-start);
  bar.onlostpointercapture=()=>bar.onpointermove=null;
 };
 bar.onkeydown=e=>{
  const keys=vertical?['ArrowUp','ArrowDown']:['ArrowLeft','ArrowRight'];
  if(keys.includes(e.key)){e.preventDefault();begin()(e.key===keys[0]?-32:32)}
 };
 return bar;
}
function stack(parent,items,vertical,render){
 let prev;
 items.forEach((item,i)=>{
  const el=render(item,i);el.style.flexGrow=item.w;
  if(i)parent.append(divider(prev,el,vertical,items[i-1],item));
  parent.append(el);prev=el;
 });
}
const menu=$('moveMenu');
function options(ids,trigger){
 const choices=$('destinations');choices.replaceChildren();
 const pick=$('placement');
 const add=(label,fn)=>{
  const b=make('moveOption','button');b.textContent=label;b.onclick=()=>{menu.close();fn()};choices.append(b);
 };
 $('moveTitle').textContent=ids.length>1?'Move group':'Move '+nameOf(ids[0]);
 const own=holder(ids[0]);
 if(ids.length===1&&own.ids.length>1)add('Separate from group',()=>splitOff(ids[0]));
 const targets=cells().filter(g=>g!==own);
 pick.parentElement.hidden=!targets.length;
 for(const g of targets)add(g.ids.map(nameOf).join(' + '),()=>move(ids,g.ids[0],pick.value));
 if(!choices.childElementCount){announce('Add another terminal to arrange panes');return}
 menu.showModal();
}
$('dismissMove').onclick=()=>menu.close();
paths.grip='M9 5h.1M15 5h.1M9 12h.1M15 12h.1M9 19h.1M15 19h.1';
function grip(handle,ids,title,whole=false){
 let button=handle.querySelector('.grip');
 if(!button){button=make('grip','button');button.innerHTML=icon('grip');handle.prepend(button)}
 button.title='Move '+title+' · Drag or click';button.setAttribute('aria-label','Move '+title);
 button.onclick=e=>{if(e.detail&&button.ignore)return;options(ids,button)};
 handle.onpointerdown=e=>{
  if(e.button!==0||!e.isPrimary||e.target.closest('.zoom')||maximized||drag)return;
  button.ignore=false;
  const startX=e.clientX,startY=e.clientY;
  (e.target.closest('.grip')||handle).setPointerCapture(e.pointerId);
  drag={handle,button,ids,title,startX,startY,whole};
 };
}
function clearPreview(){
 panes.querySelectorAll('[data-drop]').forEach(el=>el.removeAttribute('data-drop'));
}
const ghost=$('moveGhost');
function preview(x,y){
 const d=drag;if(!d)return;
 if(!d.active){
  if(Math.hypot(x-d.startX,y-d.startY)<6)return;
  d.active=true;d.button.ignore=true;ghost.hidden=false;
  d.source=d.handle.closest(d.whole?'.unit':'.console');
  d.source.classList.add('lifting');
 }
 clearPreview();d.drop=null;
 ghost.style.left=Math.max(4,Math.min(innerWidth-200,x+12))+'px';
 ghost.style.top=Math.max(4,Math.min(innerHeight-56,y+14))+'px';
 ghost.textContent=d.title;
 const under=document.elementFromPoint(x,y),unit=under?.closest('.unit');
 if(!unit)return;
 const g=unit.group,other=g.ids.find(id=>!d.ids.includes(id));
 if(!other)return;
 const r=unit.getBoundingClientRect(),dx=(x-r.left)/r.width,dy=(y-r.top)/r.height;
 let side=dx<.24?'left':dx>.76?'right':dy<.17?'above':dy>.83?'below':'join';
 if(g===holder(d.ids[0])&&side==='join')side=dx<.5?'left':'right';
 unit.dataset.drop=side;
 d.drop={target:other,side};
 ghost.textContent=side==='join'?'Group with '+nameOf(other):'Place '+side;
}
document.addEventListener('pointermove',e=>{
 if(!drag||!e.isPrimary)return;
 preview(e.clientX,e.clientY);
 if(drag.active){
  const r=panes.getBoundingClientRect();
  panes.scrollBy(e.clientX<r.left+28?-18:e.clientX>r.right-28?18:0,e.clientY<r.top+28?-18:e.clientY>r.bottom-28?18:0);
 }
});
function finish(cancel){
 if(!drag)return;
 const d=drag;drag=null;clearPreview();ghost.hidden=true;
 d.source?.classList.remove('lifting');
 if(d.active&&!cancel&&d.drop)move(d.ids,d.drop.target,d.drop.side);
 setTimeout(()=>d.button.ignore=false,0);
}
document.addEventListener('pointerup',()=>finish(false));
document.addEventListener('pointercancel',()=>finish(true));
window.addEventListener('blur',()=>finish(true));
document.addEventListener('keydown',e=>{
 if($('terminals').hidden||menu.open)return;
 if(e.key==='Escape'&&drag)finish(true);
 if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='z'&&!e.target.closest('input,textarea,select')&&!drag){e.preventDefault();$('undoLayout').click()}
});
function drawBoard(){
 $('undoLayout').disabled=!board.history.length;
 announce(maximized?'Focused view · Esc to restore':'Drag headers together to group · Drop at edges to split');
 if(maximized){panes.append(sessions.get(maximized).node);return}
 if(!board.data.rows.length)return;
 const desk=make('desk');panes.append(desk);

 const width=Math.min(288,Math.max(220,panes.clientWidth-40));
 const height=g=>g.ids.length*248+(g.ids.length>1?52+(g.ids.length-1)*12:0);
 stack(desk,board.data.rows,true,r=>{
  const row=make('deskRow');
  row.style.minHeight=Math.max(...r.cells.map(height))+'px';
  row.style.minWidth=(r.cells.length*(width+12)-12)+'px';
  stack(row,r.cells,false,g=>{
   const unit=make('unit');unit.group=g;unit.style.minWidth=width+'px';
   if(g.ids.length>1){
    unit.classList.add('joined');
    const head=make('groupHead');head.textContent='Group · '+g.ids.length+' agents';
    grip(head,[...g.ids],'group',true);unit.append(head);
   }
   const weights=g.ids.map((id,i)=>({get w(){return g.sizes[i]},set w(v){g.sizes[i]=v}}));
   stack(unit,weights,true,(_,i)=>{
    const id=g.ids[i],el=sessions.get(id).node;
    grip(el.querySelector('.consoleHead'),[id],nameOf(id));
    return el;
   });
   return unit;
  });
  return row;
 });
}

function paint(){
 const list=team.agents.filter(a=>a.space===select.value);
 loadBoard(list);const layout=board.data.mode;
 if(!list.some(a=>a.id===maximized))maximized=null;
 panes.dataset.layout=maximized?'focus':layout;
 panes.style.setProperty('--count',Math.max(1,list.length));
 panes.style.setProperty('--columns',Math.max(1,Math.min(list.length,Math.floor((panes.clientWidth-20)/312),Math.ceil(Math.sqrt(list.length+1)))));
 $('arrange').querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',!maximized&&layout===b.dataset.layout));
 panes.replaceChildren();
 if(!list.length)line(panes,'empty','No agents assigned. Move an agent here in Team Builder and save the team.');
 for(const a of list){
  if(!sessions.has(a.id))sessions.set(a.id,create(a));
  const x=sessions.get(a.id),node=x.node,face=centers[a.face??team.agents.indexOf(a)];
  node.hidden=!!maximized&&maximized!==a.id;
  node.querySelector('strong').textContent=a.name;
  node.querySelector('small').textContent=[a.role,a.model].filter(Boolean).join(' · ');
  const avatar=node.querySelector('.avatar');
  if(face)avatar.style.setProperty('--face',((face[0]-34)/1403*100)+'% '+((face[1]-34)/854*100)+'%');
  else{avatar.style.backgroundImage='none';avatar.textContent=a.name.slice(0,1)}
  const status=node.querySelector('.consoleStatus');
  status.classList.toggle('busy',a.face===2);
  status.textContent=a.face===2?'Reviewing':a.face==null?'Preview':'Idle';
  x.log.setAttribute('aria-label',a.name+' output');
  x.box.setAttribute('aria-label','Message '+a.name);
  x.zoom.title=(maximized?'Restore layout for ':'Maximize ')+a.name;
  x.zoom.setAttribute('aria-label',x.zoom.title);
  x.zoom.innerHTML=icon(maximized?'restore':'expand'); }
 drawBoard();
 for(const a of list){const x=sessions.get(a.id);x.log.scrollTop=x.top}
}
function open(){
 const last=select.value;
 select.replaceChildren(...team.spaces.map(w=>new Option(w.name,w.id)));
 select.value=team.spaces.some(w=>w.id===last)?last:(team.agents[0]?.space||team.spaces[0].id);
 paint();
}
function use(t){
 if(!Array.isArray(t?.agents)||!t.agents.length||!Array.isArray(t.spaces)||!t.spaces.length)return;
 if(!t.agents.every(a=>typeof a.name==='string'&&typeof a.id==='string'&&t.spaces.some(w=>w.id===a.space)))return;
 remember();team=t;
 if(!$('terminals').hidden)open();
}
try{
 const draft=JSON.parse(localStorage.getItem('aichat.team.v1'));
 use(draft?.done?draft:JSON.parse(localStorage.getItem('aichat.saved.roster')));
}catch{}
window.addEventListener('message',e=>{
 if(e.source!==builder.contentWindow||e.data?.kind!=='team-saved')return;
 use(e.data);
 try{localStorage.setItem('aichat.saved.roster',JSON.stringify(team))}catch{}
});
select.onchange=()=>{remember();maximized=null;paint()};
for(const [id,title] of [['grid','Grid'],['columns','Columns'],['rows','Rows']]){
 const b=document.createElement('button');b.dataset.layout=id;b.title=title;b.setAttribute('aria-label',title);b.innerHTML=icon(id)+'<span>'+title+'</span>';
 b.onclick=()=>{preset(id)};
 $('arrange').append(b);
}
window.addEventListener('resize',()=>{
 if($('terminals').hidden||drag||maximized||!board)return;
 remember();
 if(board.data.mode==='grid'&&!board.history.length)board.data=arrange(cells(),'grid');
 paint();
});
document.addEventListener('keydown',e=>{
 if(!menu.open&&e.key==='Escape'&&maximized&&!$('terminals').hidden){
 const prev=sessions.get(maximized);remember();maximized=null;paint();prev.zoom.focus();
 }
});
$('terminals').addEventListener('enter',open);
$('terminals').addEventListener('leave',remember);
switchWorkspace('terminals');
})();
