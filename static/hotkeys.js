import {read, save} from './suite/settings.js';

export const defaults = {
  fullscreen:['F11'], settings:['F12'], refresh:['F5','Ctrl+R'], reload:['Ctrl+F5','Ctrl+Shift+R'],
  zoom:['Ctrl+Wheel'], close:['Ctrl+W','Alt+W'], stop:['Esc ×5'],
};
for (let i=1; i<=24; i++) defaults['screen'+i] = ['Alt+F'+i];

export const reserved = ['Ctrl+W','Alt+W','Alt+F4','Ctrl+Wheel','F5','Ctrl+R','Ctrl+F5','Ctrl+Shift+R','F11','F12'];
function readLegacy(key) {
  try { return localStorage.getItem(key); } catch { return null; }
}

export function composerPair() {
  const pair=(read('composer','') || readLegacy('dtu.lastComposer') || 'Enter|Shift+Enter').split('|');
  return pair.length===2 && pair.every(k=>/^(Ctrl\+)?(Shift\+)?(Alt\+)?Enter$/.test(k)) && pair[0]!==pair[1] ? pair : ['Enter','Shift+Enter'];
}
export function bindings() {
  try {
    const parsed = JSON.parse(read('hotkeys','{}'));
    return {...defaults, ...Object.fromEntries(Object.entries(parsed).filter(([id,keys]) =>
      Object.hasOwn(defaults,id) && Array.isArray(keys) && keys.every(k=>typeof k==='string')))};
  } catch { return {...defaults}; }
}
export function assign(id, keys) {
  const map = bindings();
  map[id] = [...new Set(keys)];
  const changes = Object.entries(map).filter(([name,list])=>JSON.stringify(list)!==JSON.stringify(defaults[name]));
  save('hotkeys', JSON.stringify(Object.fromEntries(changes)));
}
export function brakeMode() {
  return !bindings().stop.length ? 'disabled' : readLegacy('showEmergencyStop')==='off' ? 'hidden' : 'enabled';
}
export function setBrake(mode) {
  localStorage.setItem('showEmergencyStop',mode==='hidden'?'off':'on');
  if (mode==='disabled') assign('stop',[]);
  else if (!bindings().stop.length) assign('stop',defaults.stop);
  window.dispatchEvent(new Event('brake-preference'));
}

export function chord(e) {
  const key = e.type==='wheel' ? 'Wheel' : ['mousedown','contextmenu'].includes(e.type) ?
    [null,'Middle-click','Right-click','Mouse 4','Mouse 5'][e.button] :
    e.key==='Escape' ? 'Esc' : e.key===' ' ? 'Space' : e.key?.length===1 ? e.key.toUpperCase() : e.key;
  if (!key || ['Control','Alt','Shift','Meta','AltGraph','Dead','Process'].includes(key)) return '';
  return [e.ctrlKey && 'Ctrl',e.altKey && 'Alt',e.shiftKey && 'Shift',e.metaKey && 'Meta',key].filter(Boolean).join('+');
}

let capture;
export function record(callback) { capture=callback; }
export function installHotkeys({roster,select,settings,desktop,workspace,stop,fit}) {
  let taps = [], map = bindings();
  const native = (action)=>window.chrome.webview.postMessage({action,target:workspace().id});
  window.addEventListener('suite-change',e=>{
    if (e.detail==='hotkeys') {
      map=bindings();
      taps=[];
      window.dispatchEvent(new Event('brake-preference'));
    }
  });
  function dispatch(key,delta,repeat) {
    if (!key) return false;
    if (capture) {
      if (!repeat) capture(key);
      taps=[];
      return true;
    }
    if (key==='Esc' && map.stop.includes('Esc ×5')) {
      if (repeat) return false;
      const now=performance.now();
      taps=taps.filter(t=>now-t<=2000);
      taps.push(now);
      if (taps.length<5) return false;
      key='Esc ×5';
    }
    taps=[];
    const id=Object.keys(map).find(name=>map[name].includes(key));
    if (!id) return reserved.includes(key);
    if (repeat) return true;
    if (id.startsWith('screen')) {
      const space=roster()[Number(id.slice(6))-1];
      if (space) select(space);
    } else if (id==='settings') settings();
    else if (id==='stop') stop();
    else if (id==='zoom') {
      if (desktop) native(delta>0?'zoomOut':'zoomIn');
      else {
        const style=document.documentElement.style;
        style.zoom=Math.max(.5,Math.min(3,Number(style.zoom||1)+(delta>0?-.1:.1)));
        fit();
      }
    } else if (desktop) native(id);
    else if (id==='fullscreen') {
      if (document.fullscreenElement) document.exitFullscreen();
      else document.documentElement.requestFullscreen();
    } else if (id==='close') window.close();
    else location.reload();
    return true;
  }
  function input(e) {
    if (!e.isTrusted || e.isComposing || (e.type==='mousedown' && !e.button)) return;
    if (dispatch(chord(e),e.deltaY,e.repeat)) {
      e.preventDefault();
      e.stopImmediatePropagation();
    }
  }
  for (const type of ['keydown','wheel','mousedown']) window.addEventListener(type,input,{capture:true,passive:false});
  window.addEventListener('contextmenu',e=>{
    if (capture || Object.values(map).some(keys=>keys.includes(chord(e)))) {
      e.preventDefault();
      e.stopImmediatePropagation();
    }
  },true);
  desktop?.onAccelerator?.(key=>dispatch(key));
  return dispatch;
}
