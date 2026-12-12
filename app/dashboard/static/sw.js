/* Minimal service worker: keeps the app shell available and never caches API responses (journal data stays live). */
const VERSION = 'tj-shell-v1';
const SHELL = ['/static/style.css', '/static/app.js', '/static/extras.js', '/static/indicators.js', '/static/mobile.js', '/static/attachments.js', '/static/lwc.js',
  '/static/icons/icon-192.png', '/static/icons/icon-512.png'];

self.addEventListener('install', e => {
  e.waitUntil(caches.open(VERSION).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()).catch(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== VERSION).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  const r = e.request, u = new URL(r.url);
  if (r.method !== 'GET' || u.origin !== location.origin || u.pathname.startsWith('/api/')) return;   // API: always network
  if (u.pathname.startsWith('/static/')) {                      // static files: network first, cached copy only when offline
    e.respondWith(fetch(r).then(res => { if (res.ok) { const copy = res.clone(); caches.open(VERSION).then(c => c.put(r, copy)); } return res; })
      .catch(() => caches.match(r)));
  }
});
