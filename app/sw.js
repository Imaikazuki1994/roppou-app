// オフラインで動かすための仕組み（Service Worker）。
// ・アプリ本体：手元の控えをすぐ返し、裏で新しい版を取って差し替える
// ・法令データ（data/<ID>.json?v=取得日）：一度取ったら控えを使う。改正で取得日が変わると別の URL になる
// ・一覧（data/index.json）：まずネットで新しいものを取り、だめなら控えを使う
const SHELL = 'roppou-shell-v4';
const DATA = 'roppou-data';
const FILES = ['./', 'index.html', 'style.css', 'app.js', 'manifest.webmanifest', 'icon-192.png', 'icon-512.png', 'apple-touch-icon.png'];

self.addEventListener('install', (e) => {
  const indexPath = new URL('data/index.json', self.registration.scope).pathname;
  e.waitUntil(
    caches.open(SHELL).then((c) => c.addAll(FILES))
      .then(() => fetch(indexPath).then((r) => r.ok && caches.open(DATA).then((c) => c.put(indexPath, r))).catch(() => {}))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== SHELL && k !== DATA).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.origin !== location.origin) return;

  if (url.pathname.endsWith('/data/index.json')) {
    e.respondWith(
      fetch(e.request).then((r) => {
        const copy = r.clone();
        caches.open(DATA).then((c) => c.put(url.pathname, copy));
        return r;
      }).catch(() => caches.open(DATA).then((c) => c.match(url.pathname))
        .then((hit) => hit || new Response('[]', { status: 503, headers: { 'Content-Type': 'application/json' } })))
    );
    return;
  }

  if (url.pathname.includes('/data/') && url.searchParams.has('v')) {
    e.respondWith(
      caches.open(DATA).then((c) => c.match(e.request).then((hit) => hit || fetch(e.request).then((r) => {
        if (r.ok) c.put(e.request, r.clone());
        return r;
      })))
    );
    return;
  }

  // アプリ本体
  e.respondWith(
    caches.open(SHELL).then((c) => {
      const key = e.request.mode === 'navigate' ? 'index.html' : e.request;
      return c.match(key).then((hit) => {
        const net = fetch(e.request).then((r) => {
          if (r.ok && e.request.mode !== 'navigate') c.put(e.request, r.clone());
          return r;
        });
        return hit || net;
      });
    })
  );
});
