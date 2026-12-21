import {providerPreferences} from './team-choices.js';
import { inlinePack, settingsShell, localSpaces, read } from './suite/settings.js';
import { isBuilder } from './web-workspaces.js';
import { store, workspace } from './workspace-store.js';
import { createOpenSettings } from './dialogs/settings.js';

export function installSettings({tabs, transport, desktop, applyTheme, scheduleSave, scheduleFit, terminals, updateTabs}) {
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
  window.addEventListener('suite-save', ({detail:{name,value}})=>{
    settings().suitePreferences = {...settings().suitePreferences,[name]:value};
    scheduleSave();
  });
  window.addEventListener('brake-preference',()=>{
    const enabled = localStorage.getItem('showEmergencyStop') !== 'off';
    if (settings().showEmergencyStop === enabled) return;
    settings().showEmergencyStop = enabled;
    scheduleSave();
  });
  const shell = settingsShell({
    mount:stage, theme, setTheme, terminal,
    builderSettings:providerPreferences(() => transport.request('/api/teams/providers')),
    general(content,field) {
      field(content,'landing','Open Settings to',read('landing','terminal').replace(/^current$/, 'terminal'),
        [['terminal','Terminal'],['general','General'],['appearance','Appearance'],['sounds','Sounds']]);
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
      if (!parked) {
        publishTab(false);
        if (opener === tab) trigger.focus({preventScroll:true});
      }
      renderTab();
      scheduleFit();
    },
    onSelect(space,content,note,field) {
      if (workspace().id !== space.id) {
        if (desktop?.selectSettings) {
          shell.close();
          desktop.selectSettings(space.id);
          return;
        }
        selectTab(space);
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
  // The Settings tab never enters the saved roster or attaches a terminal.
  const tab = document.createElement('button');
  tab.type = 'button';
  tab.className = 'tab settings-workspace';
  tab.setAttribute('role','tab');
  tab.setAttribute('aria-label','Settings');
  tab.textContent = '⚙ Settings';
  let parked = null;
  let internal = false;
  // Native workspaces have separate documents. Share only the tab owner,
  // keeping draft controls in their original WebView and out of storage.
  const channel = desktop?.selectSettings ? new BroadcastChannel('termgrid.settings-tab') : null;
  let owner = null;
  function publishTab(present) {
    channel?.postMessage({id:workspace().id, present});
  }
  if (channel) {
    channel.onmessage = ({data}) => {
      if (!roster().some(space => space.id === data.id)) return;
      if (data.query) {
        if (parked || shell.active) publishTab(true);
        return;
      }
      if (data.present) {
        if (parked) {
          parked = null;
          shell.root.hidden = false;
          shell.close();
        }
        owner = data.id;
      } else if (owner === data.id) owner = null;
      renderTab();
    };
    channel.postMessage({id:workspace().id, query:true});
    window.addEventListener('pagehide', () => publishTab(false));
  }
  function selectTab(space) {
    const index = settings().workspaces.findIndex(s=>s.id===space.id);
    const tab = [...tabs.children].find(b=>b.dataset.workspace === space.id || b.dataset.workspaceIndex===String(index));
    internal = true;
    try { tab?.click(); } finally { internal = false; }
  }
  function renderTab() {
    const active = Boolean(shell.active);
    trigger.setAttribute('aria-pressed', String(active));
    if (owner && !roster().some(space => space.id === owner)) owner = null;
    if (active || parked || owner) {
      if (tab.parentNode !== tabs) tabs.append(tab);
      tab.setAttribute('aria-selected', String(active));
    } else tab.remove();
    for (const item of tabs.children) {
      if (item === tab) continue;
      if (active && item.getAttribute('aria-selected') === 'true') {
        item.dataset.behindSettings = '';
        item.setAttribute('aria-selected','false');
      } else if (!active && item.hasAttribute('data-behind-settings')) {
        delete item.dataset.behindSettings;
        item.setAttribute('aria-selected','true');
      }
    }
  }
  function park() {
    if (internal || !shell.active) return;
    parked = shell.active;
    // Release embedded panels while preserving unfinished host forms.
    if (parked === 'app:'+workspace().id && web(workspace())) shell.close();
    else shell.root.hidden = true;
    renderTab();
    scheduleFit();
  }
  function activate() {
    if (shell.active) return;
    if (owner) return desktop.selectSettings(owner);
    const landing = read('landing','terminal').replace(/^current$/, 'terminal');
    open(parked || landing);
  }
  tab.onclick = activate;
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
    const theme = inlinePack(dialog.querySelector('section[data-section=appearance]'), 'theme-packs');
    const sound = inlinePack(dialog.querySelector('section[data-section=behavior]'), 'sound-packs');
    return () => {
      theme?.();
      sound?.();
      dialog.remove();
      if (dialog.open) dialog.close();
    };
  }
  function open(id) {
    shell.update(roster());
    if (parked === id && id.startsWith('app:') && id !== 'app:'+workspace().id) {
      const space = roster().find(s => 'app:'+s.id === id);
      if (space && !space.builder && !desktop?.selectSettings) selectTab(space);
      if (!space) id = 'general';
    }
    parked = null;
    owner = null;
    shell.show(id);
    renderTab();
    if (shell.active) {
      publishTab(true);
      tab.scrollIntoView({block:'nearest',inline:'nearest'});
      shell.root.querySelector('[aria-current]')?.focus({preventScroll:true});
    }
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
    renderTab();
    for (const frame of frames.keys()) {
      if (!frame.isConnected) frames.delete(frame);
    }
  }
  new MutationObserver(refresh).observe(tabs,{childList:true});
  tabs.addEventListener('click', e => {
    if (e.target.closest('.tab') && !tab.contains(e.target)) park();
  },true);
  tabs.addEventListener('keydown', e => {
    if (e.target !== tab && ['Enter',' '].includes(e.key)) park();
  },true);
  document.querySelector('[data-action=add-workspace]')?.addEventListener('click',park,true);
  trigger.onclick = activate;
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
  desktop?.onSettings?.(()=>open(parked || 'terminal'));
  stage.querySelectorAll('.web-workspace iframe').forEach(hello);
  sync();
}
