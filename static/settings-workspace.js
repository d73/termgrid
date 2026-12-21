import {providerPreferences} from './team-choices.js';
import { settingsShell, localSpaces, read } from './suite/settings.js';
import { isBuilder } from './web-workspaces.js';
import { store, workspace, layoutStyle, layoutStyles } from './workspace-store.js';
import { createOpenSettings } from './dialogs/settings.js';

export function installSettings({tabs, transport, desktop, applyTheme, scheduleSave, scheduleFit, terminals, updateTabs, selectLayoutStyle}) {
  const trigger = document.querySelector('[data-action=settings]');
  const stage = document.querySelector('.workspace-stage');
  const settings = () => store.state.settings;
  const theme = () => settings().theme || 'system';
  const roster = () => {
    const view = desktop?.roster?.() || {};
    return localSpaces(settings().workspaces, workspace().id, view.order, view.detached)
      .map(s => ({...s, builder:isBuilder(s)}));
  };
  const web = s => s.type === 'web' && !s.builder;
  const frames = new Map();
  const volume = () => Math.max(0,Math.min(100,Number(read('volume','100')) || 0))/100;
  function post(frame, action) {
    const origin = new URL(frame.src).origin;
    frame.contentWindow?.postMessage({suite:'settings-v1', action, theme:theme(), volume:volume()},origin);
  }
  function sendPack(frame) {
    if (!frame.isConnected || !frames.has(frame)) return;
    const source = window.suitePacks?.current() || '';
    if (frames.get(frame) === source) return;
    frames.set(frame,source);
    frame.contentWindow.postMessage({suite:'settings-v1', action:'pack', source}, new URL(frame.src).origin);
  }
  document.addEventListener('termgrid:theme-pack',()=>{
    for (const frame of frames.keys()) sendPack(frame);
  });
  function sync() {
    window.suiteVolume = volume();
    for (const frame of frames.keys()) {
      if (!frame.isConnected) frames.delete(frame);
      else post(frame,'preferences');
    }
  }
  function setTheme(value) {
    applyTheme(value);
    scheduleSave();
    sync();
  }
  function toggle(name,label,value,commit,field,content) {
    field(content,name,label,value ? 'yes':'no',[['yes','On'],['no','Off']],v=>commit(v==='yes'));
  }
  const shell = settingsShell({
    mount:stage, theme, setTheme,
    builderSettings:providerPreferences(() => transport.request('/api/teams/providers')),
    general(content,field) {
      field(content,'landing','Open Settings to',read('landing','current'),
        [['current','Current workspace'],['general','General'],['appearance','Appearance'],['sounds','Sounds']]);
      toggle('brake','Show emergency stop',localStorage.getItem('showEmergencyStop') !== 'off', enabled=>{
        localStorage.setItem('showEmergencyStop',enabled?'on':'off');
        window.dispatchEvent(new Event('brake-preference'));
      },field,content);
      toggle('exit','Confirm before closing terminals',settings().confirmExit !== false,enabled=>{
        settings().confirmExit = enabled;
        scheduleSave();
      },field,content);
    },
    advanced(content,action,note) {
      note('TermGrid preferences include display, terminal and behavior settings. Team and chat data stay with their apps.');
      const dispose = terminal(content);
      const editor = content.querySelector('.settings-dialog');
      editor.classList.add('suite-utilities');
      return dispose;
    },
    onClose(opener) {
      // The iframe cannot restore its gear while another host section has focus.
      if (frames.has(opener) && document.activeElement === opener) post(opener,'focus-trigger');
      trigger.setAttribute('aria-pressed','false');
      scheduleFit();
    },
    onSelect(space,content,note,field) {
      if (workspace().id !== space.id) {
        if (desktop?.selectSettings) {
          shell.close();
          desktop.selectSettings(space.id);
          return;
        }
        const index = settings().workspaces.findIndex(s=>s.id===space.id);
        const tab = [...tabs.children].find(b=>b.dataset.workspace === space.id || b.dataset.workspaceIndex===String(index));
        internal = true;
        try { tab?.click(); } finally { internal = false; }
      }
      if (!web(space)) {
        if (workspace().id === space.id) {
          field(content,'layout','Workspace layout',layoutStyle(workspace()),
            Object.entries(layoutStyles).map(([value,[label]])=>[value,label]),selectLayoutStyle);
        }
        note('Terminal preferences apply to all grids in this session.');
        return terminal(content);
      }
      const view = stage.querySelector('.web-workspace:not([hidden])');
      const frame = view?.querySelector('iframe');
      if (!frame || workspace().id !== space.id || !local(frame)) {
        note('This site manages its own preferences. Open the workspace to change them.');
        return;
      }
      note('Connecting to '+space.name+'…');
      const timer = setTimeout(()=>{
        if (!view.classList.contains('suite-frame'))
          content.querySelector('p').textContent = 'This workspace has no connected settings panel. Reload the app to pick up updates.';
      },4500);
      if (frames.has(frame)) post(frame,'open');
      else post(frame,'hello');
      return () => {
        clearTimeout(timer);
        view.classList.remove('suite-frame', 'suite-chat');
        if (frames.has(frame)) post(frame,'close');
      };
    },
  });
  const grip = document.createElement('div');
  grip.className = 'suite-grip';
  grip.tabIndex = 0;
  grip.setAttribute('role','separator');
  grip.setAttribute('aria-orientation','vertical');
  grip.setAttribute('aria-label','Resize settings');
  shell.root.append(grip);
  function resize(width) {
    const max = Math.floor(stage.clientWidth / 2);
    const size = Math.min(max, Math.max(320, width));
    stage.style.setProperty('--settings-width', size + 'px');
    scheduleFit();
  }
  grip.onpointerdown = event => {
    if (event.button === 0) grip.setPointerCapture(event.pointerId);
  };
  grip.onpointermove = event => {
    if (grip.hasPointerCapture(event.pointerId)) resize(stage.getBoundingClientRect().right - event.clientX);
  };
  grip.onkeydown = event => {
    if (!['ArrowLeft','ArrowRight'].includes(event.key)) return;
    event.preventDefault();
    resize(shell.root.offsetWidth + (event.key === 'ArrowLeft' ? 16 : -16));
  };
  new ResizeObserver(([entry]) => {
    grip.setAttribute('aria-valuenow', Math.round(entry.contentRect.width));
    grip.setAttribute('aria-valuemin', 320);
    grip.setAttribute('aria-valuemax', Math.floor(stage.clientWidth / 2));
    scheduleFit();
  }).observe(shell.root);
  let internal = false;
  function terminal(content) {
    const dialog = document.querySelector('body > dialog.dialog').cloneNode(true);
    dialog.removeAttribute('open');
    dialog.dataset.inline = 'true';
    dialog.querySelector('.notice-stack')?.remove();
    content.append(dialog);
    createOpenSettings(dialog,{applyTheme, scheduleSave, scheduleFit, terminals, updateTabs})();
    dialog.addEventListener('close',()=>{
      if (dialog.isConnected) shell.close();
      sync();
    },{once:true});
    return () => { dialog.remove(); if (dialog.open) dialog.close(); };
  }
  function open(id) {
    shell.update(roster());
    trigger.setAttribute('aria-pressed','true');
    shell.show(id);
  }
  function local(frame) {
    return frame.src && ['127.0.0.1','localhost','[::1]'].includes(new URL(frame.src).hostname);
  }
  function hello(frame) {
    if (local(frame)) post(frame,'hello');
  }
  stage.addEventListener('load', e=>{
    if (e.target.matches?.('.web-workspace iframe')) {
      frames.delete(e.target);
      e.target.closest('.web-workspace').classList.remove('embedded-aichat');
      hello(e.target);
    }
  },true);
  window.addEventListener('message', e=>{
    if (e.data?.suite !== 'settings-v1') return;
    const frame = [...stage.querySelectorAll('.web-workspace iframe')].find(f=>f.contentWindow === e.source);
    if (!frame || !local(frame) || new URL(frame.src).origin !== e.origin) return;
    const view = frame.closest('.web-workspace');
    const active = !view.hidden && workspace().type === 'web' && !isBuilder(workspace());
    const selected = active && shell.active === 'app:'+workspace().id;
    if (e.data.action === 'ready') {
      if (!['aichat','mydash'].includes(e.data.product)) return;
      view.classList.toggle('embedded-aichat', e.data.product === 'aichat');
      frames.set(frame,null);
      sendPack(frame);
      post(frame,selected ? 'open':'preferences');
    } else if (active && frames.has(frame)) {
      if (e.data.action === 'packs') {
        open('appearance');
        shell.root.querySelector('[data-theme-packs]').click();
      }
      if (e.data.action === 'request') open('app:'+workspace().id);
      if (selected && e.data.action === 'shown') {
        view.classList.toggle('suite-chat', e.data.product === 'aichat');
        view.classList.add('suite-frame');
      }
      if (selected && e.data.action === 'closed') shell.close();
    }
  });
  function refresh() {
    shell.update(roster());
    for (const frame of frames.keys()) {
      if (!frame.isConnected) frames.delete(frame);
    }
  }
  new MutationObserver(refresh).observe(tabs,{childList:true});
  tabs.addEventListener('click',()=>{ if (!internal) shell.close(); },true);
  document.querySelector('[data-action=add-workspace]')?.addEventListener('click',()=>shell.close(),true);
  trigger.onclick = () => {
    if (shell.active) return shell.close();
    const landing = read('landing','current');
    open(landing==='current' ? 'app:'+workspace().id : landing);
  };
  window.addEventListener('keydown',e=>{
    if (shell.active && e.key === 'Escape' && !document.querySelector('dialog:modal')) {
      e.preventDefault();
      e.stopImmediatePropagation();
      shell.close();
    }
  },true);
  window.addEventListener('storage',e=>{
    if (e.key==='termgrid-theme' && ['system','light','dark'].includes(e.newValue)) {
      applyTheme(e.newValue);
      window.dispatchEvent(new CustomEvent('suite-change',{detail:'theme'}));
    }
    if (e.key==='showEmergencyStop') window.dispatchEvent(new Event('brake-preference'));
  });
  window.addEventListener('suite-change',sync);
  window.addEventListener('suite-theme',()=>{
    const control = shell.root.querySelector('[data-preference=theme]');
    if (control) control.value = theme();
    sync();
  });
  document.addEventListener('click',e=>{
    if (e.target.closest('#team-panel [data-theme-packs]')) {
      e.stopPropagation();
      open('appearance');
    }
  },true);
  desktop?.onSettings?.(()=>open('app:'+workspace().id));
  stage.querySelectorAll('.web-workspace iframe').forEach(hello);
  sync();
}
