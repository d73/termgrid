const fs = require('node:fs');
const path = require('node:path');
const source = path.resolve(__dirname, '../static/design');
const target = path.resolve(process.argv.slice(2).find(arg => arg !== '--editor-only') || path.join(__dirname, '../../aiChat'), 'static/design');
if (!fs.existsSync(path.join(target, 'chat.css'))) throw Error('Expected aiChat with the visual refresh installed');
// The downloadable editor must work offline. Embed the runtime's validated
// compiler and example packs so editor and installed packs cannot drift.
const read = name => fs.readFileSync(path.join(source, name), 'utf8').replaceAll('\r\n', '\n');
const runtime = read('theme-packs.js');
let editor = read('Theme-Editor.html');
function section(text, start, end) {
  const i = text.indexOf(start), j = text.indexOf(end, i + 1);
  if (i < 0 || j < 0) throw Error('Missing editor boundary ' + start);
  return text.slice(i, j);
}
const compiler = section(runtime, '    const targets', '    function compatible') +
  section(runtime, '    function compile(', '    const key = (chat');
editor = editor.replace(section(editor, '    const targets', 'if(mapping)'), () => compiler);
const assetsLine = section(editor, 'const assets=', '\n');
const assets = JSON.parse(assetsLine.slice('const assets='.length, -1));
// Keep the offline xterm renderer in step with the live pane.
const renderer = section(read('../terminals.js'), 'function applyTerminalAppearance(', '\n}');
assets.js = assets.js.replace(section(assets.js, 'function applyTerminalAppearance(', '\n}'), () => renderer);
assets.packs = ['pre-installed/Default.css', 'user-created/Midnight-Lake.css', 'pre-installed/Aurora.css']
  .map(name => read('../../../themes/' + name)).concat('');
assets.css[0] = assets.css[0].replace('--mark:#ff5a00;', '--mark:var(--ui-mark);');
editor = editor.replace(assetsLine, () => 'const assets=' + JSON.stringify(assets).replaceAll('<', '\\u003c') + ';');
fs.writeFileSync(path.join(source, 'Theme-Editor.html'), editor);
if (process.argv.includes('--editor-only')) {
  fs.copyFileSync(path.join(source, 'Theme-Editor.html'), path.join(target, 'Theme-Editor.html'));
  console.log('Updated both offline theme editors');
  process.exit(0);
}
for (const name of ['shared.css','Geist-Variable.woff2','GeistMono-Variable.woff2','OFL.txt',
  'theme-packs.js','sound-packs.js','theme-packs.css','Theme-Editor.html']) {
  const dest = path.join(target, name);
  if (fs.existsSync(dest) && !name.endsWith('.woff2') &&
      read(name).trimEnd() === fs.readFileSync(dest, 'utf8').replaceAll('\r\n', '\n').trimEnd()) continue;
  fs.copyFileSync(path.join(source, name), dest);
}
console.log('Updated aiChat shared styles from TermGrid');
