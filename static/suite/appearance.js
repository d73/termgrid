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
  family.setAttribute('aria-label', title+' font');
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

export function renderAppearance(content,chats,show,{settings,theme,setTheme,chatFrame,post,scheduleFit}) {
  content.innerHTML = `<p>Set the look of all workspaces, then adjust text for each app.</p>
    <div class="mode-card">
      <div><div><strong>Display mode</strong><small>Applies to TermGrid and embedded aiChat.</small></div>
        <div role="group" aria-label="Display mode"><button data-mode="system">◐　System</button><button data-mode="light">☀　Day</button><button data-mode="dark">☾　Night</button></div></div>
      <div><div><strong>Theme pack</strong><small>Mix a skin and palette, or install a CSS pack.</small></div>
        <button data-theme-packs>Browse themes　›</button></div>
    </div>
    <h3>Text &amp; preview</h3><div class="font-grid"></div>
    <p>Changes apply immediately.</p>`;
  const buttons = content.querySelectorAll('[data-mode]');
  function refresh() {
    for (const button of buttons) button.setAttribute('aria-pressed',String(button.dataset.mode === theme()));
  }
  refresh();
  window.addEventListener('suite-theme',refresh);
  for (const button of buttons) button.onclick = ()=>setTheme(button.dataset.mode);
  const grid = content.querySelector('.font-grid');
  grid.append(preview('TermGrid terminal','PS C:\\DTU> npm test\n✓ 24 tests passed\nPS C:\\DTU> ▏',
    terminalFonts.map(name=>[name,name]),settings().fontFamily || 'Consolas',settings().fontSize || 14,
    ({font,size})=>{
      if (font) settings().fontFamily = font;
      if (size) settings().fontSize = size;
      setTheme(theme());
      scheduleFit();
    }));
  const controller = new AbortController();
  for (const chat of chats) {
    const link = document.createElement('button');
    link.textContent = chat.name+' palette and contrast ›';
    link.onclick = ()=>show('palette:'+chat.id);
    content.append(link);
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
        slot.replaceChildren(preview(chat.name+' messages','Forge　 9:42 AM\nAll checks passed. Ready for review.',
          detail.options,detail.font,detail.size,change=>post(frame,'typography',change)));
      },{once:true,signal:controller.signal});
      post(frame,'typography');
    }
    document.addEventListener('suite-chat-ready',connectFrame,{signal:controller.signal});
    connectFrame();
  }
  return ()=>{
    controller.abort();
    window.removeEventListener('suite-theme',refresh);
  };
}
