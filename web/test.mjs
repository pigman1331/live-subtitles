// 在真的瀏覽器裡開啟成品，用真實語音影片測試：node test.mjs chromium|webkit <輸出資料夾> <影片...>
import * as pw from 'playwright';
import http from 'http'; import fs from 'fs'; import path from 'path';
const [, , name, out, ...clips] = process.argv;
const types = { html: 'text/html', js: 'text/javascript', mjs: 'text/javascript', css: 'text/css', wasm: 'application/wasm', png: 'image/png', webmanifest: 'application/json' };
const srv = http.createServer((q, r) => {
  let p = path.join('../docs', decodeURIComponent(q.url.split('?')[0])); if (p.endsWith('/')) p += 'index.html';
  fs.readFile(p, (e, d) => e ? r.writeHead(404).end() : r.writeHead(200, { 'content-type': types[p.split('.').pop()] || 'application/octet-stream' }).end(d));
}).listen(8123);
const ctx = await pw[name].launchPersistentContext(`/tmp/p-${name}`, { ...(process.env.MIC ? { permissions: ['microphone'], args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', `--use-file-for-fake-audio-capture=${process.env.MIC}`] } : {}), viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, ...(name === 'webkit' ? { userAgent: pw.devices['iPhone 15'].userAgent } : {}) });
const page = await ctx.newPage(); const log = [];
page.on('console', (m) => log.push(m.text())); page.on('pageerror', (e) => log.push('PAGEERROR ' + e.message));
await page.goto('http://localhost:8123/'); await page.waitForTimeout(3000);
if (process.env.MT) await page.selectOption('#mt', process.env.MT);
const res = { isolated: await page.evaluate(() => crossOriginIsolated) };
await page.screenshot({ path: `${out}/${name}-home.png` });
if (process.env.MIC) {
  await page.click('#mic');
  await page.waitForFunction(() => document.querySelectorAll('#lines li').length >= 3, null, { timeout: 240000 }).catch((e) => log.push(String(e)));
  res.mic = { status: await page.textContent('#status'), srt: await page.locator('#lines li').allTextContents() };
  if (!res.mic.srt.length) delete res.mic.srt;
}
for (const c of clips) {
  const t = Date.now();
  await page.setInputFiles('#file', c);
  await page.waitForFunction(() => /字幕完成/.test(document.getElementById('status').textContent) || document.getElementById('status').classList.contains('bad'), null, { timeout: 420000 }).catch((e) => log.push(String(e)));
  const r = { s: (Date.now() - t) / 1000, status: await page.textContent('#status') };
  if (await page.isEnabled('#srt')) {
    const d = page.waitForEvent('download', { timeout: 5000 }).catch(() => null);
    await page.click('#srt'); const f = await d; if (f) r.srt = fs.readFileSync(await f.path(), 'utf8');
    await page.evaluate(() => { document.getElementById('video').currentTime = 3; }); await page.waitForTimeout(800);
    await page.screenshot({ path: `${out}/${name}-${path.basename(c)}.png` });
  }
  res[path.basename(c)] = r;
  await page.click('#back');
}
res.log = log.slice(-15);
fs.writeFileSync(`${out}/${name}.json`, JSON.stringify(res, null, 1)); console.log(JSON.stringify(res, null, 1));
await ctx.close(); srv.close();
process.exit(Object.values(res).some((r) => r?.srt || /完成，共 [1-9]/.test(r?.status)) ? 0 : 1);
