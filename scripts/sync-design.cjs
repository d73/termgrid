const fs = require('node:fs');
const path = require('node:path');
const source = path.resolve(__dirname, '../static/design');
const target = path.resolve(process.argv[2] || path.join(__dirname, '../../aiChat'), 'static/design');
if (!fs.existsSync(path.join(target, 'chat.css'))) throw Error('Expected aiChat with the visual refresh installed');
for (const name of ['shared.css','Geist-Variable.woff2','GeistMono-Variable.woff2','OFL.txt',
  'theme-packs.js','theme-packs.css','Aurora.css','Midnight-Lake.css','Default.css','Theme-Editor.html']) {
  fs.copyFileSync(path.join(source, name), path.join(target, name));
}
console.log('Updated aiChat shared styles from TermGrid');
