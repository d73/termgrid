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
function save(name, value) {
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

export function settingsShell({mount, builderSettings, standalone, onSelect, onClose, theme, setTheme, general, advanced, terminal}) {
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
  function draw() {
    nav.replaceChildren();
    const entry = (id, label) => {
      const button = action(nav,label,()=>show(id));
      button.dataset.section = id;
      if (id === selected) button.setAttribute('aria-current','page');
    };
    const group = text => {
      const title = document.createElement('small');
      title.textContent = text;
      nav.append(title);
    };
    if (general) entry('general','General');
    entry('appearance','Appearance');
    if (!standalone) entry('sounds','Sounds');
    if (terminal) entry('terminal','Terminal');
    const apps = terminal ? roster.filter(s=>s.type==='web') : roster;
    if (apps.length) group(terminal ? 'Apps' : 'Workspaces');
    for (const space of apps) entry('app:' + space.id,space.name);
    if (roster.some(s=>s.builder) || (advanced && (terminal || roster.some(s=>s.type!=='web')))) group('Tools');
    if (roster.some(s=>s.builder)) entry('providers','AI providers');
    if (advanced && (terminal || roster.some(s=>s.type!=='web'))) entry('advanced','Advanced');
  }
  function show(id) {
    if (root.hidden) {
      previousFocus = document.activeElement;
      root.hidden = false;
      if (standalone) root.showModal();
    }
    if (selected === id && nav.querySelector('[aria-current]') && !root.hidden && cleanup) return;
    cleanup?.();
    cleanup = null;
    selected = id;
    draw();
    const tab = nav.querySelector('[aria-current]');
    if (!tab) return show('appearance');
    heading.textContent = tab.textContent;
    content.replaceChildren();
    root.querySelector('.suite-page').scrollTop = 0;
    if (id === 'general') general(content,field);
    else if (id === 'terminal') cleanup = terminal(content);
    else if (id === 'advanced') cleanup = advanced(content, action, note);
    else if (id === 'appearance') {
      field(content,'theme','Display mode',theme(),[['system','System'],['light','Day'],['dark','Night']],setTheme);
      cleanup = inlinePack(content, 'theme-packs');
    } else if (id === 'sounds') {
      const volume = field(content,'volume','Alert volume (%)',read('volume','100'));
      Object.assign(volume,{type:'number',min:'0',max:'100',required:true});
      cleanup = inlinePack(content, 'sound-packs');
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
        input.value = e.detail === 'theme' ? theme() : read(e.detail,input.value);
    }
  });
  return {show,close,root,get active(){ return !root.hidden && selected; },
    update(spaces) {
      const unchanged = spaces.length === roster.length && spaces.every((s,i) =>
        ['id','name','type','builder'].every(k => s[k] === roster[i][k]));
      roster = spaces;
      if (unchanged) return;
      if (root.hidden) return;
      draw();
      const current = nav.querySelector('[aria-current]');
      if (!current) show('appearance');
      else heading.textContent = current.textContent;
    },
  };
}
