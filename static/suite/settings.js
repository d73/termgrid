// Each window owns its navigation. Workspace IDs are opaque, labels may repeat.
export function localSpaces(spaces, id, order, away = []) {
  const byId = new Map(spaces.map(s => [s.id, s]));
  return (order ?? [...byId.keys()]).filter(key =>
    away.includes(id) ? key === id : !away.includes(key)
  ).map(key => byId.get(key)).filter(Boolean);
}

const key = 'suite.settings.v1.';
export function read(name, fallback) {
  try { return localStorage.getItem(key + name) ?? fallback; } catch { return fallback; }
}
export function save(name, value) {
  localStorage.setItem(key + name, value);
  window.dispatchEvent(new CustomEvent('suite-save', {detail:{name,value}}));
  window.dispatchEvent(new CustomEvent('suite-change', {detail: name}));
}
globalThis.addEventListener?.('storage', e => {
  if (e.key?.startsWith(key)) window.dispatchEvent(new CustomEvent('suite-change', {detail:e.key.slice(key.length)}));
});

export function defaults() {
  const provider = read('provider', '');
  return {
    provider,
    size: Math.min(32, Math.max(1, parseInt(read('size','4'),10) || 4)),
    type: ['0','1','2','3'].includes(read('type','0')) ? Number(read('type','0')) : 0,
  };
}

function field(container, name, label, value, options, commit = v => save(name,v)) {
  const row = document.createElement('label');
  row.className = 'suite-field';
  const input = document.createElement(options ? 'select' : 'input');
  if (options) for (const [id,text] of options) input.add(new Option(text,id));
  else input.maxLength = 100;
  input.value = value;
  input.onchange = () => {
    if (input.reportValidity()) commit(input.value.trim());
  };
  input.dataset.preference = name;
  row.append(label,input);
  container.append(row);
  return input;
}

function action(container, text, click) {
  const button = document.createElement('button');
  button.type = 'button';
  button.textContent = text;
  button.onclick = click;
  container.append(button);
  return button;
}

// Reuse the loaded library and its event handlers across Settings sections.
export function inlinePack(host, id) {
  const editor = document.getElementById(id);
  if (!editor) return;
  for (const button of editor.querySelectorAll('button')) button.type = 'button';
  host.append(editor);
  editor.show();
  editor.dispatchEvent(new Event('pack-open'));
  return () => {
    editor.close();
    document.body.append(editor);
  };
}

export function displayMode(mode) {
  if (mode !== 'system') return mode;
  return matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
}

export function settingsShell({mount, builderSettings, standalone, onSelect, onClose, theme, setTheme, general, advanced, terminal, hotkeys, themes, appearance, alertTarget}) {
  const root = document.createElement(standalone ? 'dialog' : 'section');
  root.className = 'suite-settings';
  root.setAttribute('aria-label','Settings');
  root.hidden = true;
  root.innerHTML = '<aside><header><strong>Settings</strong><button type="button" aria-label="Close settings">×</button></header><nav aria-label="Settings sections"></nav></aside><section class="suite-page"><h2></h2><div class="suite-content"></div></section>';
  const nav = root.querySelector('nav');
  const content = root.querySelector('.suite-content');
  const heading = root.querySelector('h2');
  let selected, roster = [], cleanup, previousFocus;
  mount.append(root);
  function close() {
    if (root.hidden) return;
    root.hidden = true;
    cleanup?.();
    cleanup = null;
    if (standalone) root.close();
    previousFocus?.focus({preventScroll:true});
    onClose?.(previousFocus);
  }
  root.querySelector('header button').onclick = close;
  root.oncancel = e => { e.preventDefault(); close(); };
  const note = text => {
    const p = document.createElement('p');
    p.textContent = text;
    content.append(p);
  };
  const search = document.createElement('input');
  search.type = 'search';
  search.placeholder = 'Search settings      Ctrl K';
  search.setAttribute('aria-label','Search settings');
  if (terminal) nav.before(search);
  function focusSearch() {
    search.focus();
    search.select();
  }
  root.addEventListener('keydown', e => {
    if (terminal && (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      focusSearch();
    }
  });
  const keywords = {
    themes:'theme color import preview edit delete wallpaper',
    appearance:'display mode system day night font text size color palette contrast cursor blink',
    sounds:'volume mute bell mention notifications',
    hotkeys:'hotkeys mouse keyboard mappings right click composer shortcuts refresh reload zoom fullscreen',
    advanced:'restore workspace reopen closed tabs team builder',
    terminal:'paste copy scrollback behavior queue steer attention emergency stop confirm exit',
    layout:'toolbar controls', away:'email smtp', server:'history data'
  };
  const icons = {hotkeys:'⌨',general:'☷',themes:'◈',appearance:'◐',sounds:'♫',terminal:'⌨',profile:'◎',
    layout:'▤',away:'✉',server:'▱',advanced:'⚙',providers:'◇',app:'▣'};
  const collapsed = new Set();
  function filter() {
    const query = search.value.trim().toLowerCase();
    let group;
    for (const item of nav.children) {
      if (!item.dataset.section) {
        group = item;
        group.hidden = Boolean(query);
        if (terminal) group.setAttribute('aria-expanded',String(Boolean(query) || !collapsed.has(group.dataset.group)));
        continue;
      }
      if (terminal && !query) {
        item.hidden = group.getAttribute('aria-expanded') === 'false';
        continue;
      }
      const words = keywords[item.dataset.section.split(':')[0]] || '';
      item.hidden = ![group?.textContent,item.textContent,words].join(' ').toLowerCase().includes(query);
      if (!item.hidden && group) group.hidden = false;
    }
  }
  search.oninput = filter;
  search.onkeydown = e => {
    if (e.key === 'Enter') nav.querySelector('[data-section]:not([hidden])')?.click();
  };
  function draw() {
    nav.replaceChildren();
    let header;
    const entry = (id, label) => {
      const button = action(nav,label,()=>{ search.value = ''; show(id); });
      if (terminal) button.dataset.icon = icons[id.split(':')[0]] || '';
      button.dataset.section = id;
      if (header) button.dataset.parent = header.dataset.group;
      if (id === selected) button.setAttribute('aria-current','page');
    };
    const group = (text,key = text) => {
      if (terminal) {
        header = action(nav,text,()=>{
          search.value = '';
          if (collapsed.has(key)) collapsed.delete(key);
          else collapsed.add(key);
          filter();
        });
        header.dataset.group = key;
        return;
      }
      const title = document.createElement('small');
      title.textContent = text;
      nav.append(title);
    };
    if (terminal) group('Shared');
    if (general && !terminal) entry('general','General');
    if (themes) entry('themes','Themes');
    entry('appearance','Appearance');
    if (!standalone) entry('sounds',terminal ? 'Alerts & sounds' : 'Sounds');
    const chats = roster.filter(s=>s.chat);
    if (terminal) {
      group('TermGrid');
      entry('terminal','Terminal');
    }
    for (const chat of chats) {
      group(chats.length === 1 ? 'aiChat' : chat.name,'chat:'+chat.id);
      if (terminal && chats.length > 1) entry('alerts:'+chat.id,'Alerts & sounds');
      entry('profile:'+chat.id,'Profile');
      entry('layout:'+chat.id,'Layout & controls');
      entry('away:'+chat.id,'Away & email');
      entry('server:'+chat.id,'Server & data');
    }
    if (!terminal && roster.length) {
      group('Workspaces');
      for (const space of roster) entry('app:' + space.id,space.name);
    }
    if (hotkeys || roster.some(s=>s.builder) || (advanced && (terminal || roster.some(s=>s.type!=='web')))) group('Tools');
    if (hotkeys) entry('hotkeys','Mouse & Hotkeys');
    if (terminal) {
      for (const space of roster.filter(s=>s.builder)) entry('app:' + space.id,space.name);
    }
    if (roster.some(s=>s.builder)) entry('providers','AI providers');
    if (advanced && (terminal || roster.some(s=>s.type!=='web'))) entry('advanced','Advanced');
  }
  function show(id, force = false) {
    if (id === 'sounds' && alertTarget) {
      const target = alertTarget(roster.filter(s=>s.chat));
      if (target) id = 'alerts:'+target.id;
    }
    if (root.hidden) {
      search.value = '';
      collapsed.clear();
      previousFocus = document.activeElement;
      root.hidden = false;
      if (standalone) root.showModal();
    }
    if (!force && selected === id && nav.querySelector('[aria-current]') && cleanup) {
      filter();
      nav.querySelector('[aria-current]').focus({preventScroll:true});
      return;
    }
    cleanup?.();
    cleanup = null;
    selected = id;
    draw();
    const subpage = id.split(':')[0];
    const chat = roster.find(s=>s.chat && subpage+':'+s.id === id);
    const tab = nav.querySelector('[aria-current]') || (chat && nav.querySelector('[data-section="'+(subpage==='alerts'?'sounds':'appearance')+'"]'));
    if (!tab) return show(themes ? 'themes' : 'appearance');
    if (terminal) {
      tab.setAttribute('aria-current','page');
      collapsed.delete(tab.dataset.parent);
    }
    filter();
    heading.textContent = tab.textContent;
    content.replaceChildren();
    root.querySelector('.suite-page').scrollTop = 0;
    const chats = roster.filter(s=>s.chat);
    if (chat) cleanup = onSelect(chat,content,note,field,subpage);
    else if (id === 'general') general(content,field);
    else if (id === 'hotkeys') cleanup = hotkeys(content);
    else if (id === 'terminal') cleanup = terminal(content);
    else if (id === 'advanced') cleanup = advanced(content, action, note);
    else if (id === 'themes' && themes) cleanup = themes(content,show);
    else if (id === 'appearance' && appearance) {
      cleanup = appearance(content,chats,show);
    } else if (id === 'appearance') {
      field(content,'theme','Display mode',displayMode(theme()),[['light','Day'],['dark','Night']],setTheme);
      cleanup = inlinePack(content, 'theme-packs');
    } else if (id === 'sounds') {
      const volume = field(content,'volume','Alert volume (%)',read('volume','100'));
      Object.assign(volume,{type:'number',min:'0',max:'100',required:true});
      if (!terminal) cleanup = inlinePack(content, 'sound-packs');
      note('Applies to terminal bells and aiChat alerts. Individual mute settings still apply.');
    } else if (id === 'providers') {
      note('Choose model and effort defaults for new agents. Existing assignments keep their settings.');
      builderSettings?.(content,field,true);
    } else {
      const space = roster.find(s=>'app:'+s.id === id);
      if (space.builder) {
        note('Defaults for new teams. Saved teams and drafts keep their own choices.');
        field(content,'type','Team type',read('type','0'),[['0','Software'],['1','Marketing'],['2','Social media'],['3','Custom team']]);
        const size = field(content,'size','Number of agents',defaults().size);
        Object.assign(size,{type:'number',min:'1',max:'32',required:true});
        builderSettings?.(content,field,false);
      } else cleanup = onSelect(space,content,note,field);
    }
    if (!root.hidden) {
      const current = nav.querySelector('[aria-current]');
      current?.focus({preventScroll:true});
      current?.scrollIntoView({block:'nearest', inline:'nearest'});
    }
  }
  window.addEventListener('suite-change', e => {
    for (const input of content.querySelectorAll('[data-preference]')) {
      if (input.dataset.preference === e.detail && input !== document.activeElement)
        input.value = e.detail === 'theme' ? displayMode(theme()) : read(e.detail,input.value);
    }
  });
  return {show,close,root,focusSearch,get active(){ return !root.hidden && selected; },
    update(spaces) {
      const unchanged = spaces.length === roster.length && spaces.every((s,i) =>
        ['id','name','type','builder','chat'].every(k => s[k] === roster[i][k]));
      roster = spaces;
      if (unchanged) return;
      if (root.hidden) return;
      draw();
      filter();
      const current = nav.querySelector('[aria-current]');
      if (selected==='hotkeys' && current) show(selected,true);
      else if (!current) show(themes ? 'themes' : 'appearance');
      else heading.textContent = current.textContent;
    },
  };
}
