import { displayMode } from './settings.js';
import { el, svgIcon } from '../dom.js';
import { themeScenes } from './theme-scenes.js';
import { terminalFonts } from '../workspace-store.js';

function preview(title, sample, options, font, size, change) {
  const card = document.createElement('section');
  card.className = 'font-card';
  card.innerHTML = '<strong></strong><div class="sample"></div><div class="font-controls"><select></select><div><button type="button">−</button><input type="number" min="10" max="32" required> px<button type="button">+</button></div></div>';
  card.querySelector('strong').textContent = title;
  const text = card.querySelector('.sample');
  text.textContent = sample;
  const family = card.querySelector('select');
  const number = card.querySelector('input');
  family.setAttribute('aria-label', title+' font family');
  number.setAttribute('aria-label', title+' font size');
  for (const [value,label] of options) family.add(new Option(label,value));
  function update(name,value) {
    family.value = name;
    number.value = value;
    text.style.fontSize = value+'px';
    text.style.fontFamily = name === 'mono' ? 'Consolas, monospace' :
      family.selectedOptions[0].text + (title === 'TermGrid terminal' ? ', monospace' : ', Segoe UI, sans-serif');
  }
  update(font,size);
  family.onchange = () => {
    update(family.value,size);
    change({font:family.value});
  };
  number.oninput = () => {
    if (!number.validity.valid) return;
    size = number.valueAsNumber;
    text.style.fontSize = size+'px';
    change({size});
  };
  number.onblur = () => { number.value = size; };
  card.querySelectorAll('button').forEach((button,index)=>{
    button.setAttribute('aria-label',(index ? 'Increase ' : 'Decrease ')+title+' font size');
    button.onclick = () => {
      number.value = Math.min(32,Math.max(10,size+(index ? 1 : -1)));
      number.oninput();
    };
  });
  return card;
}

function previewColors(light, colors, palette) {
  const bg = colors.bg || (light ? '#f6f8fc' : '#111722');
  const ink = colors.text || (light ? '#182333' : '#e2eaf4');
  const [background,color] = ({light:['#fff','#202838'],'high-contrast':['#000','#fff'],
    'match-app':[bg,ink]})[palette] || ['#111827','#dbeafe'];
  return {bg,ink,background,color};
}

export function renderThemes(content,{settings,theme,scheduleFit}) {
  content.innerHTML = `<div class="mode-card">
    <section class="theme-browser">
      <section class="theme-library">
        <section class="theme-options" tabindex="-1" aria-label="Theme choices"></section>
        <button type="button" data-theme-packs>＋ Import theme</button>
      </section>
      <section class="theme-scenes" aria-label="Theme previews"></section>
    </section>
  </div><div role="status"></div>`;
  const get = selector => content.querySelector(selector);
  const scenes = themeScenes(get('.theme-scenes'));
  const status = get('[role=status]');
  let selection = 0, colors = {};
  const packs = window.suitePacks;
  const controller = new AbortController();
  function paint() {
    const light = displayMode(theme()) === 'light';
    const {background,color} = previewColors(light, colors, settings().terminalPalette);
    scenes(light, colors, background, color);
  }
  let request = 0;
  async function sample(item) {
    const pending = ++request;
    try {
      const next = await packs.previewChoice(item);
      if (request !== pending || controller.signal.aborted) return;
      if (status.textContent === 'Unable to preview this theme.') status.textContent = '';
      colors = next;
      paint();
    } catch {
      if (request !== pending || controller.signal.aborted) return;
      colors = {};
      paint();
      status.textContent = 'Unable to preview this theme.';
    }
  }
  let editing;
  function action(icon, label, run) {
    const button = el('button', {className:'theme-action', attrs:{
      type:'button', 'aria-label':label, title:label,
    }}, svgIcon(icon));
    button.onclick = async () => {
      button.disabled = true;
      try { await run(); }
      catch (error) { status.textContent = error.message; }
      finally { button.disabled = false; }
    };
    return button;
  }
  function themes() {
    const list = get('.theme-options');
    const items = packs?.choices() || [];
    const selected = items.find(item => item.selected) || items[0];
    function themeRow(item) {
      const button = el('button', {className:'theme-select', attrs:{
        type:'button', 'aria-pressed':String(item === selected),
      }}, svgIcon('check'), el('span', {text:item.label}));
      button.onclick = async () => {
        const id = ++selection;
        status.textContent = '';
        for (const other of list.querySelectorAll('.theme-select'))
          other.setAttribute('aria-pressed',String(other === button));
        sample(item);
        const saved = await packs.applyChoice(item);
        if (id !== selection || controller.signal.aborted) return;
        if (!saved) {
          themes();
          status.textContent = 'Could not save the theme.';
          return;
        }
        scheduleFit();
      };
      const edit = action('edit', 'Edit ' + item.label, async () => {
        editing?.abort();
        editing = new AbortController();
        await packs.editChoice(item, editing.signal);
      });
      const row = el('div', {className:'theme-row'}, button, edit);
      if (item.file) row.append(action('trash', 'Delete ' + item.label, async () => {
        if (await packs.removeTheme(item.file) === false) status.textContent = 'Unable to delete this theme.';
      }));
      return row;
    }
    const byName = (a,b) => a.label.localeCompare(b.label, undefined, {numeric:true});
    const palettes = items.filter(item => !item.file).sort((a,b) =>
      Number(!!a.skin) - Number(!!b.skin) || byName(a,b));
    const files = items.filter(item => item.file).sort(byName);
    list.replaceChildren(
      el('h3', {text:'Color Palettes'}), ...palettes.map(themeRow),
      el('h3', {text:'Themes'}), ...files.map(themeRow),
    );
    if (selected) sample(selected);
  }
  paint();
  themes();
  document.addEventListener('suite-pack-list',themes,{signal:controller.signal});
  return () => { editing?.abort(); controller.abort(); };
}

export function renderAppearance(content,chats,show,{settings,theme,setTheme,scheduleSave,chatFrame,post,scheduleFit}) {
  content.innerHTML = `<div class="mode-card">
    <div><strong>Display mode</strong><div role="group" aria-label="Display mode">
      <button data-mode="system">System</button><button data-mode="light">Day</button><button data-mode="dark">Night</button>
    </div></div>
  </div><div class="font-grid"></div>`;
  const modes = content.querySelectorAll('[data-mode]');
  for (const button of modes) button.onclick = () => {
    setTheme(button.dataset.mode);
    scheduleFit();
  };
  const get = selector => content.querySelector(selector);
  const grid = get('.font-grid');
  function save(update) {
    Object.assign(settings(),update);
    scheduleSave();
    scheduleFit();
  }
  const controller = new AbortController();
  const term = preview('TermGrid terminal','PS C:\\DTU> npm test\n✓ 24 tests passed',
    terminalFonts.map(name=>[name,name]),settings().fontFamily || 'Consolas',settings().fontSize || 14,
    ({font,size})=>{
      save(font ? {fontFamily:font} : {fontSize:size});
    });
  term.insertAdjacentHTML('beforeend', `<label>Terminal palette<select name="terminalPalette">
    <option value="dark-slate">Dark slate</option><option value="match-app">Match app</option>
    <option value="high-contrast">High contrast</option><option value="light">Light</option></select></label>
    <label>Cursor style<select name="cursorStyle"><option value="block">Block</option>
    <option value="bar">Bar</option><option value="underline">Underline</option></select></label>
    <label>Cursor blink<input name="cursorBlink" type="checkbox"></label>`);
  term.querySelector('[name=terminalPalette]').setAttribute('aria-label','Terminal palette');
  term.querySelector('[name=cursorBlink]').setAttribute('aria-label','Cursor blink');
  const cursor = document.createElement('span');
  term.querySelector('.sample').append(cursor);
  for (const control of term.querySelectorAll('[name]')) {
    const key = control.name;
    if (control.type === 'checkbox') control.checked = settings()[key] !== false;
    else if (settings()[key]) control.value = settings()[key];
    control.onchange = () => {
      save({[key]:control.type === 'checkbox' ? control.checked : control.value});
      paint();
    };
  }
  function paint() {
    for (const button of modes)
      button.setAttribute('aria-pressed',String(button.dataset.mode === theme()));
    const colors = window.suitePacks?.currentColors() || {};
    const palette = term.querySelector('[name=terminalPalette]').value;
    const {bg,ink,background,color} = previewColors(displayMode(theme()) === 'light',colors,palette);
    grid.style.setProperty('--sample-bg',bg);
    grid.style.setProperty('--sample-ink',ink);
    Object.assign(term.querySelector('.sample').style,{background:colors.terminal || background,color:colors.foreground || color});
    cursor.dataset.glyph = ({block:'▮',bar:'│',underline:'▁'})[term.querySelector('[name=cursorStyle]').value];
    cursor.textContent = 'PS C:\\DTU> ';
    cursor.classList.toggle('blink',term.querySelector('[name=cursorBlink]').checked);
  }
  for (const chat of chats) {
    const link = document.createElement('button');
    link.textContent = chat.name+' palette and contrast ›';
    link.onclick = ()=>show('palette:'+chat.id);

    const slot = document.createElement('div');
    grid.append(slot);
    function connectFrame() {
      const frame = chatFrame(chat.id);
      if (!frame) {
        const connect = document.createElement('button');
        connect.textContent = 'Open '+chat.name+' to connect font controls';
        connect.onclick = ()=>show('profile:'+chat.id);
        slot.replaceChildren(connect);
        return;
      }
      slot.textContent = 'Connecting to '+chat.name+'…';
      frame.addEventListener('chat-font',({detail})=>{
        if (!Array.isArray(detail.options)) return;
        const change = update => post(frame,'typography',update);
        const card = preview(chat.name+' messages','Forge　 9:42 AM\nAll checks passed. Ready for review.',
          detail.options,detail.font,detail.size,change);
        slot.replaceChildren(card);
        // Older connected chat pages still expose these controls in their own panel.
        if (!detail.palettes || !detail.contrasts) {
          card.append(link);
          return;
        }
        const sample = card.querySelector('.sample');
        const sender = document.createElement('span');
        const [first, message] = sample.textContent.split('\n');
        sender.textContent = first;
        sample.replaceChildren(sender, message);
        const colors = {indigo:'#9192ff',green:'#42bf89',blue:'#61acff',amber:'#eeb347'};
        for (const [key,title,choices] of [['palette','Chat palette',detail.palettes],['contrast','Contrast',detail.contrasts]]) {
          const label = document.createElement('label');
          const select = document.createElement('select');
          select.setAttribute('aria-label',title);
          for (const [value,text] of choices) select.add(new Option(text,value));
          select.value = detail[key];
          const update = () => {
            if (key === 'palette') sender.style.color = colors[select.value] || '';
            else sample.style.filter = select.value === 'high' ? 'contrast(1.5)' : '';
          };
          select.onchange = () => { change({[key]:select.value}); update(); };
          update();
          label.append(title,select);
          card.append(label);
        }
      },{once:true,signal:controller.signal});
      post(frame,'typography');
    }
    document.addEventListener('suite-chat-ready',connectFrame,{signal:controller.signal});
    connectFrame();
  }
  grid.prepend(term);
  paint();
  document.addEventListener('termgrid:theme-pack',paint,{signal:controller.signal});
  window.addEventListener('suite-theme',paint,{signal:controller.signal});
  return () => controller.abort();
}
