// Service worker: network first, cache only as the offline fallback. Files with a version in their
// address (?v=) never change, so those come from the cache.
// Version 1 of this file was cache first and kept people on old code, so activate() clears its
// cache and reloads any page it was still serving.
const VERSION = 'v4';
const SHELL = `pg-shell-${VERSION}`;
const DATA = 'pg-data-v2';
const OLD_SHELL = 'pg-shell-v1';

const ASSETS = [
  '/', '/icon.svg', '/manifest.webmanifest',
  '/vendor/fonts/besley-latin-wght-normal.woff2', '/vendor/fonts/libre-franklin-latin-wght-normal.woff2', '/vendor/fonts/jetbrains-mono-latin-wght-normal.woff2',
];
// The page lists the current address of every script and style
const versioned = (page) => [...new Set(page.match(/\/[\w./-]+\?v=\w+/g))];

// Enough to open the watchlist offline. Nothing else from the API is kept.
const OFFLINE_GET = ['/api/session', '/api/quote/saved', '/api/watchlist', '/api/preferences', '/api/profiles', '/api/market-summary'];

self.addEventListener('install', (e) => {
  e.waitUntil((async () => {
    const c = await caches.open(SHELL);
    // One missing file must not block the update
    const save = (list) => Promise.all(list.map((u) => fetch(u).then((r) => (r.ok && (!u.includes('?v=') || /immutable/.test(r.headers.get('Cache-Control'))) ? c.put(u, r) : null)).catch(() => null)));
    await save(ASSETS);
    const page = await c.match('/');
    if (page) await save(versioned(await page.text()));
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', (e) => {
  e.waitUntil((async () => {
    const keys = await caches.keys();
    const fromOld = keys.includes(OLD_SHELL);
    await Promise.all(keys.filter((k) => k !== SHELL && k !== DATA).map((k) => caches.delete(k)));
    await self.clients.claim();
    if (fromOld) {
      const pages = await self.clients.matchAll({ type: 'window' });
      // Not awaited: the reload needs this worker, which only answers once activate has finished
      for (const p of pages) p.navigate(p.url).catch(() => null);
    }
  })());
});

self.addEventListener('message', (e) => {
  if (e.data === 'forget') e.waitUntil(caches.delete(DATA));
});

self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname === '/api/quote') { e.respondWith(quotes(e.request)); return; }
  if (e.request.method !== 'GET') return;
  if (OFFLINE_GET.includes(url.pathname)) { e.respondWith(networkFirst(e.request, DATA, url.pathname)); return; }
  if (url.pathname.startsWith('/api/')) return;
  if (url.searchParams.has('v')) { e.respondWith(keep(e.request, url)); return; }
  e.respondWith(networkFirst(e.request, SHELL, url.pathname === '/index.html' ? '/' : url.pathname));
});

async function keep(request, url) {
  const c = await caches.open(SHELL), key = url.pathname + url.search;
  const hit = await c.match(key);
  if (hit) return hit;
  try {
    const res = await fetch(request);
    // While the app is being updated, the address can be new and the answer still the old file.
    // The server says "immutable" only if the two match, and anything else must not be kept.
    if (res.ok && /immutable/.test(res.headers.get('Cache-Control'))) {
      const copy = res.clone();
      // Out with the previous version of the same file
      c.keys().then((all) => Promise.all(all.filter((r) => new URL(r.url).pathname === url.pathname).map((r) => c.delete(r)))).then(() => c.put(key, copy)).catch(() => {});
    }
    return res;
  } catch (err) {
    const older = await c.match(url.pathname, { ignoreSearch: true });
    if (older) return older;
    throw err;
  }
}

async function networkFirst(request, cacheName, key) {
  try {
    const res = await fetch(request);
    if (res.ok) {
      const copy = res.clone();
      caches.open(cacheName).then((c) => c.put(key, copy)).catch(() => {});
    }
    return res;
  } catch (err) {
    const hit = await caches.open(cacheName).then((c) => c.match(key));
    if (hit) return hit;
    throw err;
  }
}

// Last good quotes, marked stale when the network is gone
async function quotes(request) {
  try {
    const res = await fetch(request.clone());
    if (res.ok) {
      const copy = res.clone();
      caches.open(DATA).then((c) => c.put('/last-quote', copy)).catch(() => {});
    }
    return res;
  } catch (err) {
    const hit = await caches.open(DATA).then((c) => c.match('/last-quote'));
    if (!hit) throw err;
    const body = await hit.json();
    for (const q of Object.values(body)) if (q && typeof q === 'object') q.stale = true;
    return new Response(JSON.stringify(body), { headers: { 'Content-Type': 'application/json' } });
  }
}
