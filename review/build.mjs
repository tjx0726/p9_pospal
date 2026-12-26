import { readFileSync, mkdirSync, writeFileSync, existsSync, cpSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { join, resolve } from 'node:path';

const source = fileURLToPath(new URL('.', import.meta.url));
const read = name => readFileSync(join(source, name), 'utf8');
const template = read('../docs/london-sitemap.html');
function extract(pattern) {
  const found = template.match(pattern);
  if (!found) throw new Error('London template changed. Check the review build.');
  return found[1];
}
const data = extract(/<script type="application\/json" id="features">([\s\S]*?)<\/script>/);
const rows = JSON.parse(data);
const controls = Object.fromEntries(rows.map(r => [r.id, r.controls]));
if (!rows.length || rows.length !== Object.keys(controls).length ||
    rows.some(r => !/^[A-Z]\d+$/.test(r.id) || !Array.isArray(r.controls) ||
      r.defaultActions?.some(a => !r.controls.includes(a)))) throw new Error('Invalid catalog');
const markup = read('page.html')
  .replace('/* shared-styles */', () => extract(/<style>([\s\S]*?)<\/style>/) + read('review.css'))
  .replace('<!-- shared-logo -->', () => extract(/class="brand">\s*(<svg[\s\S]*?<\/svg>)/))
  .replace('<!-- shared-evidence -->', () => extract(/(<select id="evidence"[\s\S]*?<\/select>)/))
  .replace('<!-- catalog -->', () => data.replaceAll('<', '\\u003c'))
  .replace('/* review-client */', () => read('client.js'));
const worker = read('worker.mjs') + '\nexport default createReview(' +
  JSON.stringify(markup) + ', ' + JSON.stringify(controls) + ');\n';
const root = resolve(source, '..');
const dist = join(root, existsSync(join(root,'.openai/hosting.json')) ? 'dist' : '.local/review-build');
mkdirSync(join(dist,'server'), { recursive:true });
writeFileSync(join(dist,'server/index.js'), worker);
if (existsSync(join(root,'.openai/hosting.json'))) {
  mkdirSync(join(dist,'.openai'),{ recursive:true });
  cpSync(join(root,'.openai/hosting.json'),join(dist,'.openai/hosting.json'));
  cpSync(join(root,'drizzle'),join(dist,'drizzle'),{ recursive:true });
}
console.log('Built review website with',rows.length,'items.');
