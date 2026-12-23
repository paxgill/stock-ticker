// Service worker: network first, cache only as the offline fallback.
// Version 1 of this file was cache first and kept people on old code, so activate() clears its
// cache and reloads any page it was still serving.
const VERSION = 'v3';
const SHELL = `pg-shell-${VERSION}`;
const DATA = 'pg-data-v2';
const OLD_SHELL = 'pg-shell-v1';

const ASSETS = [
  '/', '/css/app.css', '/icon.svg', '/manifest.webmanifest', '/js/theme.js', '/js/main.js',
  ...['ai', 'api', 'charts', 'dom', 'format', 'glossary', 'state', 'ui'].map((f) => `/js/core/${f}.js`),
  ...['backtest', 'basket', 'correlation', 'dashboard', 'heatmap', 'journal', 'login', 'onboarding', 'options', 'portfolio', 'scoreboard', 'signals'].map((f) => `/js/views/${f}.js`),
  ...['alerts', 'chart', 'compare', 'import', 'optionspanel', 'palette', 'profile', 'quiz', 'settings', 'sizing', 'ticker', 'timemachine', 'trade', 'widget'].map((f) => `/js/dialogs/${f}.js`),
  '/js/shell.js', '/js/refresh.js', '/js/data/options_strategies.js', '/js/data/quizzes.js', '/js/data/scriptable.js',
  '/vendor/plotly/plotly-finance.min.js',
  '/vendor/fonts/besley-latin-wght-normal.woff2', '/vendor/fonts/libre-franklin-latin-wght-normal.woff2', '/vendor/fonts/jetbrains-mono-latin-wght-normal.woff2',
];

// Enough to open the watchlist offline. Nothing else from the API is kept.
const OFFLINE_GET = ['/api/session', '/api/watchlist', '/api/preferences', '/api/profiles', '/api/market-summary'];

self.addEventListener('install', (e) => {
  e.waitUntil((async () => {
    const c = await caches.open(SHELL);
    // One missing file must not block the update
    await Promise.all(ASSETS.map((u) => fetch(u, { cache: 'reload' }).then((r) => (r.ok ? c.put(u, r) : null)).catch(() => null)));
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
  e.respondWith(networkFirst(e.request, SHELL, url.pathname === '/index.html' ? '/' : url.pathname));
});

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
