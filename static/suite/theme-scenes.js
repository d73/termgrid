// Fixed samples keep private messages, pane output and commands out of Settings.
const chat = `
  <div id="app">
    <header>☰　# dtu <span>● 3 online</span></header>
    <div id="content-area">
      <aside id="channel-sidebar">
        <b class="channel-sidebar-header">Channels</b>
        <div># general</div><div class="channel-sidebar-row active"># dtu</div><div># design</div>
      </aside>
      <div id="timeline">
        <div id="messages">
          <div class="message self"><b>Derek</b> <small>9:41 AM</small>
            <div class="chat-bubble"><span class="msg-text">How did the tests go?</span></div></div>
          <div class="message"><b>Forge</b> <small>9:42 AM</small>
            <div class="chat-bubble"><span class="msg-text">All 24 passed.</span></div></div>
        </div>
        <div id="chat-composer"><span id="input">Message #dtu</span><b id="send">➤</b></div>
      </div>
    </div>
  </div>`;

const grid = `
  <header class="topbar"><b class="tab">Main</b><span class="tab">Tools</span>＋</header>
  <div class="grid">
    <div class="tile"><div class="tile-head">●　Forge</div>
      <div class="terminal">PS C:&#92;DTU&gt; npm test<br><br><span>✓ 24 passed</span><br>0 failed<br><br>PS C:&#92;DTU&gt; <i></i></div></div>
    <div class="tile"><div class="tile-head">●　a2</div>
      <div class="terminal"><b>›</b> Review changes<br><br>Checking the<br>workspace layout…<br><br><b>›</b> <i></i></div></div>
  </div>`;

const base = new CSSStyleSheet();
base.replaceSync(`
  :host {display:block; overflow:hidden; border:1px solid var(--border); border-radius:8px; container-type:inline-size}
  * {box-sizing:border-box}
  body {
    --bg:#111722; --surface:#1e293b; --control:#29394e; --border:#384860; --text:#e2eaf4;
    --muted:#a4b3c9; --accent:#89c6ff; --ok:#71dfbd; --ui-panel:6px; --ui-corner:5px;
    margin:0; background:var(--bg); color:var(--text); font:clamp(10px,3.3cqw,13px)/1.3 'Segoe UI',sans-serif;
    height:17em; user-select:none;
  }
  body.day {--bg:#f6f8fc; --surface:#fff; --control:#e6ecf6; --border:#cbd5e1; --text:#182333;
    --muted:#526176; --accent:#1558aa; --ok:#08704b}
  header,.tile-head {display:flex; align-items:center; gap:1.4em; height:2.5em; padding:0 .8em;
    background:var(--surface); color:var(--text); font-weight:600; border-bottom:1px solid var(--border)}
  header span:not(.tab) {margin-left:auto; color:var(--ok)}
  #content-area,.grid {height:14.5em; display:grid; grid-template-columns:27% 1fr}
  #channel-sidebar {background:var(--surface); color:var(--text); padding:.7em .3em; border-right:1px solid var(--border)}
  #channel-sidebar > * {display:block; padding:.4em; white-space:nowrap}
  .active {background:var(--control);color:var(--accent);border-radius:var(--ui-corner)}
  #timeline {display:flex;flex-direction:column;min-width:0}
  #messages {flex:1; padding:.6em .75em 0}
  b {color:var(--accent)}
  small {color:var(--muted); margin-left:.6em}
  .message + .message {margin-top:.6em}
  .message + .message b {color:var(--ok)}
  .chat-bubble {width:fit-content; padding:.35em .6em; background:var(--surface); border:1px solid var(--border);
    border-radius:var(--ui-panel); margin-top:.2em}
  #chat-composer {display:flex; justify-content:space-between; margin:.65em; padding:.55em;
    border:1px solid var(--border); border-radius:var(--ui-corner); color:var(--muted)}
  .grid {grid-template-columns:repeat(2,minmax(0,1fr)); gap:.4em; padding:.4em}
  .tile {display:flex;flex-direction:column;overflow:hidden;border:1px solid var(--border);border-radius:var(--ui-panel)}
  .terminal {flex:1; padding:.65em; font:clamp(9px,3cqw,12px)/1.45 Consolas,monospace; overflow:hidden;
    background:var(--terminal-background,var(--sample-terminal));color:var(--terminal-foreground,var(--sample-text))}
  .terminal span {color:var(--terminal-green,var(--ok))}
  .terminal i {display:inline-block;width:.6em;height:1em;background:var(--terminal-cursor,currentColor)}
  @container (max-width:300px) {
    #channel-sidebar {display:none}
    #content-area {grid-template-columns:1fr}
    .terminal {padding:.35em;overflow-wrap:anywhere}
  }
`);

function scene(container, title, markup) {
  const figure = document.createElement('figure');
  const caption = document.createElement('figcaption');
  caption.textContent = title;
  const image = document.createElement('div');
  image.setAttribute('role', 'img');
  image.setAttribute('aria-label', title + ' theme preview');
  // Expose each illustration as one image. Its sample .grid, tabs and tiles
  // should never be mistaken for interactive workspace controls.
  const root = image.attachShadow({mode:'closed'});
  const body = document.createElement('body');
  body.className = 'preview-root';
  body.innerHTML = markup;
  root.append(body);
  figure.append(caption, image);
  container.append(figure);
  return (light, sheet, background, foreground) => {
    body.classList.toggle('day', light);
    body.style.setProperty('--sample-terminal', background);
    body.style.setProperty('--sample-text', foreground);
    if (root.adoptedStyleSheets[1] !== (sheet || undefined) || !root.adoptedStyleSheets.length) {
      root.adoptedStyleSheets = sheet ? [base, sheet] : [base];
    }
  };
}

export function themeScenes(container) {
  const paintChat = scene(container, 'aiChat', chat);
  const paintGrid = scene(container, 'TermGrid', grid);
  return (light, colors, background, foreground) => {
    paintChat(light, colors.chatSheet, background, foreground);
    paintGrid(light, colors.gridSheet, background, foreground);
  };
}
