// Local-only adapter for Node 24+. Never included in the Site archive.
import { DatabaseSync } from 'node:sqlite';
import { readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { pathToFileURL } from 'node:url';
import { Buffer } from 'node:buffer';

const code = readFileSync(new URL('../.local/review-build/server/index.js',import.meta.url));
export const app = (await import('data:text/javascript;base64,' + code.toString('base64'))).default;
export function fixture() {
  const db = new DatabaseSync(':memory:');
  db.exec(readFileSync(new URL('./drizzle/0000_choices.sql',import.meta.url),'utf8'));
  const DB = {
    prepare(sql) {
      const stmt = db.prepare(sql);
      let variables = [];
      return {
        bind(...values) { variables = values; return this; },
        first() { return stmt.get(...variables); },
        all() { return {results:stmt.all(...variables)}; },
      };
    },
  };
  return {DB, TONY_EMAIL:'tony@example.test', SARA_EMAIL:'sara@example.test'};
}
export function identity(name) {
  return {
    'oai-authenticated-user-id': 'synthetic-'+name,
    'oai-authenticated-user-email': name.toLowerCase()+'@example.test',
  };
}
if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  const env = fixture();
  for (const [port,name] of [[18970,'Tony'],[18971,'Sara']]) {
    const origin = 'http://127.0.0.1:'+port;
    createServer(async (req,res) => {
      if (req.headers.host !== '127.0.0.1:'+port) { res.writeHead(403).end(); return; }
      if (req.url === '/mobile') {
        res.writeHead(200,{'Content-Type':'text/html; charset=utf-8'}).end('<iframe width="390" height="800" src="/"></iframe>');
        return;
      }
      const data = [];
      for await (const chunk of req) data.push(chunk);
      const response = await app.fetch(new Request(new URL(req.url,origin),{
        headers:{...req.headers,...identity(name)}, method:req.method,
        body:data.length ? Buffer.concat(data) : undefined,
      }),env);
      res.writeHead(response.status,Object.fromEntries(response.headers));
      res.end(Buffer.from(await response.arrayBuffer()));
    }).listen(port,'127.0.0.1',() => console.log('Synthetic '+name+': '+origin));
  }
}
