import * as pw from 'playwright';import http from 'http';import fs from 'fs';
const T={html:'text/html',js:'text/javascript',wasm:'application/wasm'};
http.createServer((q,r)=>fs.readFile('.'+q.url.split('?')[0],(e,d)=>e?r.writeHead(404).end():r.writeHead(200,{'content-type':T[q.url.split('.').pop()]||'application/octet-stream','cross-origin-opener-policy':'same-origin','cross-origin-embedder-policy':'require-corp'}).end(d))).listen(8124);
for(const n of ['chromium','webkit']){const b=await pw[n].launchPersistentContext('/tmp/prof-'+n);const p=await b.newPage();p.on('pageerror',e=>console.log('PE',e.message));
await p.goto('http://localhost:8124/w.html');await p.waitForFunction('window.ok');
try{console.log('##W',n,JSON.stringify(await p.evaluate(u=>go(u),process.argv[2]),null,1))}catch(e){console.log('##W',n,'ERR',String(e).slice(0,600))}await b.close()}
process.exit(0)
