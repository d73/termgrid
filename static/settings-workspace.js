import {editor as hotkeyEditor} from './hotkey-editor.js';
import {installHotkeys,bindings,reserved} from './hotkeys.js';
import { renderAppearance, renderThemes } from './suite/appearance.js';
import {providerPreferences} from './team-choices.js';
import { settingsShell, localSpaces, read, save } from './suite/settings.js';
import { isBuilder } from './web-workspaces.js';
import { store, workspace } from './workspace-store.js';
import { createOpenSettings } from './dialogs/settings.js';

export function installSettings({history, stop, tabs, transport, desktop, applyTheme, scheduleSave, scheduleFit, terminals, updateTabs}) {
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
        (!!chatFrame(s.id) || s.url === 'termgrid://aichat')}));
  };
  const web = s => s.type === 'web' && !s.builder;
  const frames = new Map();
  const volume = () => Math.max(0,Math.min(100,Number(read('volume','100')) || 0))/100;
  function post(frame, action, extra = {}) {
    const origin = new URL(frame.src).origin;
    if (origin==='http://127.0.0.1:'+store.state.chatPort && ['preferences','open'].includes(action)) {
      extra={...extra, shortcuts:[...reserved,...Object.values(bindings()).flat()], composer:read('composer','')};
    }
    frame.contentWindow?.postMessage({suite:'settings-v1', action, ...extra, theme:theme(), volume:volume()},origin);
  }
  function sendWorkspaceHeight(frame) {
    if (frame.closest('.embedded-aichat')) post(frame,'workspaceHeight',{height:window.innerHeight});
  }
  window.addEventListener('resize', () => {
    for (const frame of frames.keys()) {
      if (frame.isConnected) sendWorkspaceHeight(frame);
    }
  });
  function sendPack(frame) {
    if (!frame.isConnected || !frames.has(frame)) return;
    if (document.documentElement.hasAttribute('data-theme-pending')) return;
    const source = window.suitePacks?.current() || '';
    if (frames.get(frame) === source) return;
    frames.set(frame,source);
    frame.contentWindow.postMessage({suite:'settings-v1', action:'pack', source}, new URL(frame.src).origin);
  }
  new MutationObserver(() => {
    for (const frame of frames.keys()) sendPack(frame);
  }).observe(document.documentElement, {attributeFilter:['data-theme-pending']});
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
  window.addEventListener('suite-save', ({detail:{name,value}})=>{
    settings().suitePreferences = {...settings().suitePreferences,[name]:value};
    scheduleSave();
  });
  const dispatchKey=installHotkeys({roster,select:space=>{park(); selectTab(space);},settings:activate,desktop,workspace,stop,fit:scheduleFit});
  const shell = settingsShell({
    mount:stage, theme, setTheme, terminal,
    hotkeys:content=>hotkeyEditor(content,roster(),settings(),scheduleSave),
    themes(content) {
      return renderThemes(content,{settings,theme,scheduleFit});
    },
    appearance(content,chats,show) {
      const primary = chats.find(s=>s.id === workspace().id) || chats[0];
      if (primary && !chatFrame(primary.id) && workspace().id !== primary.id) {
        if (desktop?.selectSettings) {
          shell.close();
          desktop.selectSettings(primary.id,'appearance');
          return;
        }
        selectTab(primary);
      }
      return renderAppearance(content,chats,show,{settings,theme,setTheme,scheduleSave,chatFrame,post,scheduleFit});
    },
    alertTarget(chats) {
      return chats.find(chat=>chat.id === workspace().id) || chats[0];
    },
    builderSettings:providerPreferences(() => transport.request('/api/teams/providers')),
    advanced(content,action,note) {
      const row = document.createElement('div');
      row.className = 'suite-field restore-workspace';
      const label = document.createElement('label');
      label.htmlFor = 'restore-workspace';
      label.textContent = 'Restore workspace';
      const picker = document.createElement('select');
      picker.id = label.htmlFor;
      row.append(label,picker);
      const ok = action(row,'OK',()=>{
        const id = picker.value;
        if (!history.closedWorkspaces().some(space=>space.id===id)) return refreshClosed();
        shell.close();
        history.restoreWorkspace(id);
      });
      function refreshClosed() {
        const previous = picker.value;
        const spaces = history.closedWorkspaces().filter(space=>space.type!=='web' || isBuilder(space));
        picker.replaceChildren(...spaces.map(space=>new Option(space.name,space.id)));
        if (spaces.some(space=>space.id===previous)) picker.value = previous;
        if (!spaces.length) picker.add(new Option('No closed workspaces',''));
        picker.disabled = ok.disabled = !spaces.length;
      }
      refreshClosed();
      content.append(row);
      window.addEventListener('workspace-history',refreshClosed);
      note('TermGrid preferences include display, terminal and behavior settings. Team and chat data stay with their apps.');
      const dispose = terminal(content, true);
      const editor = content.querySelector('.settings-dialog');
      editor.classList.add('suite-utilities');
      return () => {
        window.removeEventListener('workspace-history',refreshClosed);
        dispose();
      };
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
  function orderEditorApps(initial = false) {
    const nav = editor?.querySelector('iframe').contentDocument?.querySelector('nav[aria-label="Sample screen"]');
    if (!nav) return;
    const apps = new Set();
    for (const space of roster()) {
      if (space.chat) apps.add('aiChat');
      else if (space.builder) apps.add('Team Builder');
      else if (!web(space) && (!space.sidePane || Object.keys(space.layout).length)) apps.add('TermGrid');
      if (space.sidePane === 'builder') apps.add('Team Builder');
      if (space.sidePane?.startsWith('chat:')) apps.add('aiChat');
    }
    // Preview IDs are positional in the standalone editor. Keep those IDs
    // stable while matching visual and keyboard order to the host window.
    const buttons = [...nav.querySelectorAll('button')];
    const order = [...new Set([...apps, ...buttons.map(button => button.textContent)])];
    nav.style.readingFlow = 'flex-visual';
    for (const button of buttons) {
      const index = order.indexOf(button.textContent);
      button.style.order = String(index);
      if (initial && index === 0 && button.getAttribute('aria-pressed') !== 'true') button.click();
    }
  }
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
      editor.querySelector('iframe').addEventListener('load', () => orderEditorApps(true));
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
    orderEditorApps();
    channel?.postMessage({id:workspace().id, editor:true});
    renderTab();
    editorTab.scrollIntoView({block:'nearest', inline:'nearest'});
    editor.querySelector('iframe').focus();
  }
  editorTab.onclick = showEditor;
  document.addEventListener('termgrid:open-theme-editor', event => {
    event.preventDefault();
    // Reopening from Themes targets the current theme. Switching tabs keeps the draft.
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
    open();
  }
  tab.onclick = activate;
  function terminal(content, advanced = false) {
    const dialog = document.querySelector('body > dialog.dialog').cloneNode(true);
    dialog.removeAttribute('open');
    dialog.dataset.inline = 'true';
    dialog.querySelector('.notice-stack')?.remove();
    content.append(dialog);
    createOpenSettings(dialog,{transport: advanced ? transport : null, applyTheme, scheduleSave, scheduleFit, terminals, updateTabs})();
    dialog.addEventListener('close',()=>{
      if (dialog.isConnected) shell.close();
      sync();
    },{once:true});
    return () => {
      dialog.remove();
      if (dialog.open) dialog.close();
    };
  }
  function open(id) {
    parkEditor();
    shell.update(roster());
    if (parked === id && id?.startsWith('app:') && id !== 'app:'+workspace().id) {
      const space = roster().find(s => 'app:'+s.id === id);
      if (space && !space.builder && !desktop?.selectSettings) selectTab(space);
      if (!space) id = 'themes';
    }
    parked = null;
    owner = null;
    shell.show(id || 'themes');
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
    if (local(frame)) post(frame,'hello',{side:frame.classList.contains('side-chat')});
  }
  stage.addEventListener('load', e=>{
    if (e.target.matches?.('.web-workspace iframe, iframe.side-chat')) {
      frames.delete(e.target);
      e.target.closest('.web-workspace')?.classList.remove('embedded-aichat');
      hello(e.target);
    }
  },true);
  window.addEventListener('message', e=>{
    if (e.data?.suite !== 'settings-v1') return;
    const frame = [...stage.querySelectorAll('.web-workspace iframe, iframe.side-chat')].find(f=>f.contentWindow === e.source);
    if (!frame || !local(frame) || new URL(frame.src).origin !== e.origin) return;
    const view = frame.closest('.web-workspace') || frame;
    const active = view !== frame && !view.hidden && workspace().type === 'web' && !isBuilder(workspace());
    const selected = active && embedded(shell.active);
    if (e.origin==='http://127.0.0.1:'+store.state.chatPort && frames.has(frame)) {
      if (e.data.action==='shortcut' && !view.hidden && document.activeElement===frame && typeof e.data.key==='string') {
        dispatchKey(e.data.key,e.data.delta,false);
        return;
      }
      if (e.data.action==='composerPair' && typeof e.data.pair==='string' && e.data.pair.length<64)
        localStorage.setItem('dtu.lastComposer',e.data.pair);
    }
    if (e.data.action === 'typography' && frames.has(frame) && view.classList.contains('embedded-aichat')) {
      frame.dispatchEvent(new CustomEvent('chat-font',{detail:e.data}));
    }
    if (selected && frames.has(frame) && e.data.action === 'search') shell.focusSearch();
    if (e.data.action === 'ready') {
      if (!['aichat','mydash'].includes(e.data.product)) return;
      view.classList.toggle('embedded-aichat', e.data.product === 'aichat');
      frames.set(frame,null);
      sendWorkspaceHeight(frame);
      sendPack(frame);
      refresh();
      if (e.data.product === 'aichat') document.dispatchEvent(new Event('suite-chat-ready'));
      post(frame,selected ? 'open':'preferences',{section:selected ? shell.active.split(':')[0] : undefined});
    } else if (active && frames.has(frame)) {
      if (e.data.action === 'volume' && shell.active === 'alerts:'+workspace().id &&
          view.classList.contains('embedded-aichat') && Number.isInteger(e.data.percent) &&
          e.data.percent >= 0 && e.data.percent <= 100) {
        save('volume',String(e.data.percent));
      }
      if (e.data.action === 'packs') {
        open('themes');
        shell.root.querySelector('.theme-options')?.focus();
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
    orderEditorApps();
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
    if (e.key !== 'Escape' || document.querySelector('dialog:modal')) return;
    const editing = editor && !editor.hidden;
    if (!editing && !shell.active) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    if (editing) editor.querySelector('button').click();
    else shell.close();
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
      open('themes');
    }
  },true);
  desktop?.onSettings?.(section=>section === 'theme-editor' ? showEditor() : open(section));
  stage.querySelectorAll('.web-workspace iframe, iframe.side-chat').forEach(hello);
  sync();
}
