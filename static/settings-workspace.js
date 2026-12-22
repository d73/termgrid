import { renderAppearance } from './suite/appearance.js';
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
  const chatFrame = id => [...stage.querySelectorAll('.embedded-aichat iframe')]
    .find(frame=>frame.dataset.workspaceId === id);
  const roster = () => {
    const view = desktop?.roster?.() || {};
    return localSpaces(settings().workspaces, workspace().id, view.order, view.detached)
      .map(s => ({...s, builder:isBuilder(s), chat:s.type === 'web' &&
        (!!chatFrame(s.id) || /^aiChat$/i.test(s.name) || /^http:\/\/(localhost|127\.0\.0\.1):8338(?:\/|$)/.test(s.url))}));
  };
  const web = s => s.type === 'web' && !s.builder;
  const frames = new Map();
  const volume = () => Math.max(0,Math.min(100,Number(read('volume','100')) || 0))/100;
  function post(frame, action, extra = {}) {
    const origin = new URL(frame.src).origin;
    frame.contentWindow?.postMessage({suite:'settings-v1', action, ...extra, theme:theme(), volume:volume()},origin);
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
  function workspaceControls(content,field) {
    toggle('brake','Show emergency stop',localStorage.getItem('showEmergencyStop') !== 'off', enabled=>{
      settings().showEmergencyStop = enabled;
      localStorage.setItem('showEmergencyStop',enabled?'on':'off');
      scheduleSave();
      window.dispatchEvent(new Event('brake-preference'));
    },field,content);
    toggle('exit','Confirm before closing terminals',settings().confirmExit !== false,enabled=>{
      settings().confirmExit = enabled;
      scheduleSave();
    },field,content);
  }
  const shell = settingsShell({
    mount:stage, theme, setTheme, terminal,
    appearance(content,chats,show) {
      const primary = chats.find(s=>s.id === workspace().id) || chats[0];
      if (!chatFrame(primary.id) && workspace().id !== primary.id) {
        if (desktop?.selectSettings) {
          shell.close();
          desktop.selectSettings(primary.id,'appearance');
          return;
        }
        selectTab(primary);
      }
      return renderAppearance(content,chats,show,{settings,theme,setTheme,chatFrame,post,scheduleFit});
    },
    alerts(content,chats,show,field,action) {
      field(content,'attentionAlert','TermGrid attention',settings().attentionAlert || 'mute',
        [['mute','Mute'],['visual','Visual'],['bell','Bell']],value=>{
          settings().attentionAlert = value;
          scheduleSave();
        });
      for (const chat of chats) action(content,chat.name+' alerts and sounds ›',()=>show('alerts:'+chat.id));
    },
    builderSettings:providerPreferences(() => transport.request('/api/teams/providers')),
    general(content,field) {
      field(content,'landing','Open Settings to',read('landing','terminal').replace(/^current$/, 'terminal'),
        [['terminal','Terminal'],['general','General'],['appearance','Appearance'],['sounds','Sounds']]);
      if (!roster().some(s=>s.chat)) workspaceControls(content,field);
    },
    workspaces:workspaceControls,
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
    onSelect(space,content,note,field,section) {
      if (workspace().id !== space.id) {
        if (desktop?.selectSettings) {
          shell.close();
          desktop.selectSettings(space.id,section ? section+':'+space.id : 'app:'+space.id);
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
      if (frames.has(frame)) post(frame,'open',{section});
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
  // Like Settings, the editor owns no panes and never enters the saved layout.
  // Park the iframe in place so a tab change preserves its draft and images.
  const editorTab = document.createElement('button');
  editorTab.type = 'button';
  editorTab.className = 'tab theme-editor-tab';
  editorTab.setAttribute('role', 'tab');
  editorTab.textContent = 'Theme Editor';
  let editor = null, editorOwner = null;
  function parkEditor() {
    if (!editor || editor.hidden) return;
    editor.hidden = true;
    renderTab();
    scheduleFit();
  }
  function showEditor() {
    if (editorOwner) return desktop.selectSettings(editorOwner, 'theme-editor');
    park();
    if (!editor) {
      editor = window.suitePacks.editorView(false);
      stage.append(editor);
      editor.querySelector('button').onclick = () => {
        parkEditor();
        editor.remove();
        editor = null;
        channel?.postMessage({id:workspace().id, editor:false});
        renderTab();
        if (parked) activate();
        else trigger.focus();
      };
    }
    editor.hidden = false;
    channel?.postMessage({id:workspace().id, editor:true});
    renderTab();
    editorTab.scrollIntoView({block:'nearest', inline:'nearest'});
    editor.querySelector('iframe').focus();
  }
  editorTab.onclick = showEditor;
  document.addEventListener('termgrid:open-theme-editor', event => {
    event.preventDefault();
    // Reopening from Appearance targets the current theme. Switching tabs keeps the draft.
    editor?.querySelector('iframe').contentWindow?.loadCurrentTheme?.();
    showEditor();
  });
  tabs.addEventListener('click', event => {
    if (event.target.closest('.tab') && !editorTab.contains(event.target)) parkEditor();
  }, true);
  document.querySelector('[data-action=add-workspace]')?.addEventListener('click', parkEditor, true);


  if (channel) {
    channel.onmessage = ({data}) => {
      if (!roster().some(space => space.id === data.id)) return;
      if (typeof data.editor === 'boolean') {
        if (data.editor) editorOwner = data.id;
        else if (editorOwner === data.id) editorOwner = null;
        renderTab();
        return;
      }
      if (data.query) {
        if (editor) channel.postMessage({id:workspace().id,editor:true});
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
    window.addEventListener('pagehide', () => {
      if (editor) channel.postMessage({id:workspace().id,editor:false});
      publishTab(false);
    });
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
    const editing = editor && !editor.hidden;
    if (editorOwner && !roster().some(space => space.id === editorOwner)) editorOwner = null;
    if (editor || editorOwner) {
      if (editorTab.parentNode !== tabs) tabs.append(editorTab);
      editorTab.setAttribute('aria-selected', String(Boolean(editing)));
    } else editorTab.remove();
    for (const item of tabs.children) {
      if (item === tab || item === editorTab) continue;
      if ((active || editing) && item.getAttribute('aria-selected') === 'true') {
        item.dataset.behindSettings = '';
        item.setAttribute('aria-selected','false');
      } else if (!active && !editing && item.hasAttribute('data-behind-settings')) {
        delete item.dataset.behindSettings;
        item.setAttribute('aria-selected','true');
      }
    }
  }
  function park() {
    if (internal || !shell.active) return;
    parked = shell.active;
    // Release embedded panels while preserving unfinished host forms.
    if (embedded(parked) && web(workspace())) shell.close();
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
    if (roster().some(space=>space.chat)) {
      dialog.classList.add('unified-terminal');
      dialog.querySelector('.settings-tabs [aria-label="Terminal"]')?.click();
      return () => {
        dialog.remove();
        if (dialog.open) dialog.close();
      };
    }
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
    parkEditor();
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
  function embedded(id) {
    return ['app','profile','layout','away','server','alerts','palette'].some(key=>id === key+':'+workspace().id);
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
    const selected = active && embedded(shell.active);
    if (e.data.action === 'typography' && frames.has(frame) && view.classList.contains('embedded-aichat')) {
      frame.dispatchEvent(new CustomEvent('chat-font',{detail:e.data}));
    }
    if (selected && frames.has(frame) && e.data.action === 'search') shell.focusSearch();
    if (e.data.action === 'ready') {
      if (!['aichat','mydash'].includes(e.data.product)) return;
      view.classList.toggle('embedded-aichat', e.data.product === 'aichat');
      frames.set(frame,null);
      sendPack(frame);
      refresh();
      if (e.data.product === 'aichat') document.dispatchEvent(new Event('suite-chat-ready'));
      post(frame,selected ? 'open':'preferences',{section:selected ? shell.active.split(':')[0] : undefined});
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
  trigger.onclick = () => shell.active ? shell.close() : activate();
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
  desktop?.onSettings?.(section=>section === 'theme-editor' ? showEditor() : open(section || parked || 'terminal'));
  stage.querySelectorAll('.web-workspace iframe').forEach(hello);
  sync();
}
