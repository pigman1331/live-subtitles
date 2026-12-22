// 離線可用，並加上多執行緒所需的標頭
const V = 'subs-2';
const SHELL = ['./', 'app.js', 'worker.js', 'style.css', 'mic-worklet.js', 'manifest.webmanifest', 'icon-180.png'];
addEventListener('install', (e) => { skipWaiting(); e.waitUntil(caches.open(V).then((c) => c.addAll(SHELL))); });
addEventListener('activate', (e) => e.waitUntil((async () => {
  for (const k of await caches.keys()) if (k.startsWith('subs-') && k !== V) await caches.delete(k);
  await clients.claim();
})()));
const isolate = (r) => {
  if (!r || r.status === 0) return r;
  const h = new Headers(r.headers);
  h.set('Cross-Origin-Opener-Policy', 'same-origin');
  h.set('Cross-Origin-Embedder-Policy', 'require-corp');
  h.set('Cross-Origin-Resource-Policy', 'same-origin');
  return new Response(r.body, { status: r.status, statusText: r.statusText, headers: h });
};
addEventListener('fetch', (e) => {
  const u = new URL(e.request.url);
  if (u.origin !== location.origin || e.request.method !== 'GET') return;
  e.respondWith((async () => {
    const c = await caches.open(V);
    const big = /\/(ort|llm)\//.test(u.pathname);
    if (big) { const hit = await c.match(e.request); if (hit) return isolate(hit); }
    try {
      const r = await fetch(e.request);
      if (r.ok && r.status === 200) e.waitUntil(c.put(e.request, r.clone()));
      return isolate(r);
    } catch (err) {
      const hit = await c.match(e.request, { ignoreSearch: true });
      if (hit) return isolate(hit);
      throw err;
    }
  })());
});
