import {save} from './suite/settings.js';
import {assign,bindings,defaults,record,composerPair} from './hotkeys.js';

const paths = {
  Edit:'M4 16L16 4l4 4L8 20H4z M13 7l4 4',
  Delete:'M3 6h18 M9 6V3h6v3 M6 6l1 15h10l1-15 M10 10v7 M14 10v7',
  'Revert to default':'M4 10a8 8 0 1 1 1 7 M4 4v6h6'
};

export function editor(content,spaces,settings,scheduleSave) {
  const labels = {fullscreen:'Toggle fullscreen',settings:'Open Settings',refresh:'Refresh screen',reload:'Reload screen'};
  spaces.slice(0,24).forEach((s,i)=>labels['screen'+(i+1)]='Screen '+(i+1)+' · '+s.name);
  Object.assign(labels,{zoom:'Zoom in or out',paste:'Terminal right-click',send:'Send message',newline:'New line',close:'Close window',stop:'Emergency Stop'});
  const box=document.createElement('div');
  box.className='keymap';
  content.append(box);
  function draw() {
    record(null);
    box.replaceChildren();
    const map=bindings();
    function node(parent,tag,text) {
      const el=document.createElement(tag);
      el.textContent=text;
      parent.append(el);
      return el;
    }
    const note=node(box,'p','Applies throughout DTU. Reload bypasses the cache. Send and new line apply in chat.');
    note.setAttribute('role','status');
    const table=node(box,'table','');
    const header=table.createTHead().insertRow();
    for (const name of ['Action','Assigned key(s)','Edit','Delete','Revert to default']) {
      const col=node(header,'th',name);
      if (paths[name]) {
        col.setAttribute('aria-label',name);
        col.textContent='';
      }
    }
    const body=table.createTBody();
    for (const [id,label] of Object.entries(labels)) {
      const row=body.insertRow();
      row.dataset.binding=id;
      row.insertCell().textContent=label;
      const value=row.insertCell();
      if (id==='send' || id==='newline') {
        const index=id==='send'?0:1;
        const pair=composerPair();
        const select=node(value,'select','');
        select.setAttribute('aria-label',label);
        for (const key of ['Enter','Shift+Enter','Ctrl+Enter','Alt+Enter','Ctrl+Shift+Enter','Ctrl+Alt+Enter','Shift+Alt+Enter','Ctrl+Shift+Alt+Enter'])
          select.add(new Option(key,key));
        select.value=pair[index];
        select.onchange=()=>{
          if (pair[1-index]===select.value) pair[1-index]=pair[index];
          pair[index]=select.value;
          save('composer',pair.join('|'));
          draw();
        };
        value.colSpan=4;
        continue;
      }
      if (id==='paste') {
        const select=node(value,'select','');
        select.setAttribute('aria-label','Terminal right-click');
        select.disabled=Object.values(map).some(keys=>keys.includes('Right-click'));
        if (select.disabled) select.title='Remove the global right-click binding to use the terminal action.';
        select.add(new Option('Right-click → Menu','menu'));
        select.add(new Option('Right-click → Paste','paste'));
        select.value=settings.rightClick||'menu';
        select.onchange=()=>{
          settings.rightClick=select.value;
          scheduleSave();
        };
        value.colSpan=4;
        continue;
      }
      const keys=map[id];
      value.textContent=keys.join('  /  ')||'Unmapped';
      function commit(next) {
        if (next.some(k=>k.endsWith('Enter') || k==='Tab' || k.length===1)) {
          box.querySelector('p').textContent='Use a modifier for typing keys. Enter combinations are reserved for the composer.';
          return;
        }
        const conflict=Object.keys(map).find(other=>other!==id && map[other].some(k=>next.includes(k)));
        if (conflict) {
          box.querySelector('p').textContent='Already assigned to '+(labels[conflict]||conflict)+'. Remove that binding first.';
          return;
        }
        assign(id,next);
        draw();
      }
      function edit() {
        draw();
        const target=box.querySelector('[data-binding="'+id+'"] td:nth-child(2)');
        target.replaceChildren();
        for (const key of keys) {
          const remove=node(target,'button',key+' ×');
          remove.setAttribute('aria-label','Remove '+key);
          remove.onclick=()=>commit(keys.filter(k=>k!==key));
        }
        const add=node(target,'button','+ Record');
        add.onclick=()=>{
          add.textContent='Press shortcut…';
          box.querySelector('p').textContent='Press a key combination or mouse button. Esc cancels.';
          add.onblur=()=>{ record(null); add.textContent='+ Record'; };
          record(key=>{
            record(null);
            add.textContent='+ Record';
            if (key==='Esc') return draw();
            commit([...keys,key]);
          });
        };
        node(target,'button','Done').onclick=draw;
        add.focus();
      }
      for (const [name,path] of Object.entries(paths)) {
        const button=node(row.insertCell(),'button','');
        button.title=name+' · '+label;
        button.setAttribute('aria-label',button.title);
        button.innerHTML='<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="'+path+'"/></svg>';
        button.disabled=name==='Delete'?!keys.length:name!=='Edit' && JSON.stringify(keys)===JSON.stringify(defaults[id]);
        button.onclick=()=>name==='Edit'?edit():commit(name==='Delete'?[]:defaults[id]);
      }
    }
  }
  draw();
  return ()=>record(null);
}
