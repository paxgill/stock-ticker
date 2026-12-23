// Quotes, auto refresh and price alerts
import { api, onProviderProblem } from './core/api.js';
import { $, $$ } from './core/dom.js';
import { S, emit, listKey, setSuggestions, suggestionsFresh, validSymbol } from './core/state.js';
import { price } from './core/format.js';
import { toast } from './core/ui.js';

let inFlight = null;
export function refreshQuotes({ quiet = false } = {}) {
  if (!S.watchlist.length) { emit('quotes'); return Promise.resolve(); }
  // A ticker added while a refresh is running is not in that request, so go round once more
  inFlight ||= run(quiet).then(() => (S.quoteError || wanted().every((s) => s in S.quotes) ? null : run(true))).finally(() => { inFlight = null; });
  return inFlight;
}
const wanted = () => [...new Set([...S.watchlist, ...S.portfolio].map((t) => t.symbol))];

const asOf = (list) => Date.now() - Math.max(0, ...list.map((q) => q.age_s || 0)) * 1000;

// The last prices the server saved, to have something on screen while new ones are on their way.
// The status line gives their age, and they stay grey if they're old.
export async function loadSaved() {
  const saved = await api.get('/api/quote/saved'), list = Object.values(saved);
  if (!list.length || S.lastQuotes) return;
  Object.assign(S, { quotes: saved, saved: true, lastQuotes: asOf(list) });
}

async function run(quiet) {
  let mine = null;
  emit('refreshing', true);
  const before = Object.fromEntries(Object.entries(S.quotes).map(([k, q]) => [k, q?.price]));
  try {
    const symbols = wanted();
    const asked = symbols.filter(validSymbol);
    if (asked.some((s) => !S.quotes[s]?.price) || (S.saved && Date.now() - S.lastQuotes > every())) firstPrices(asked, (mine = {}));
    const data = asked.length ? await api.post('/api/quote', { tickers: asked }) : {};
    symbols.filter((s) => !validSymbol(s)).forEach((s) => { data[s] = { error: 'This is not a valid ticker. Remove it and add it again.' }; });
    if (mine) mine.done = true;
    Object.assign(S, { quotes: data, quoteError: null, first: {}, firstAt: null });
    const good = Object.values(data).filter((q) => q && !q.error);
    S.saved = false;
    if (good.length && !good.every((q) => q.stale)) S.lastQuotes = asOf(good.filter((q) => !q.stale));
    window.electronAPI?.sendQuotes?.(data);
    emit('quotes');
    pulse(before);
    checkAlerts();
    loadStatus(good.length < symbols.length || good.some((q) => q.stale));
    details = loadDetails();
  } catch (e) {
    if (mine) mine.done = true;
    Object.assign(S, { first: {}, firstAt: null });
    S.quoteError = e;
    S.saved = false;
    if (e.code === 'rate_limited' || e.code === 'provider_down') S.provider = { ...S.provider, provider: e.code === 'rate_limited' ? 'rate_limited' : 'down', message: e.message };
    emit('quotes');
    if (!quiet && e.code !== 'auth_required') toast(e.message, 'error');
  } finally { emit('refreshing', false); emit('rail'); }
}

// The whole quotes need each stock's history, one Yahoo request each. All the prices fit in one or
// two, so they go on screen first. run.done means the real thing won.
async function firstPrices(symbols, run) {
  try {
    const got = await api.post('/api/quote/first', { tickers: symbols }), list = Object.values(got);
    if (run.done || !list.length) return;
    Object.assign(S, { first: got, firstAt: asOf(list) });
    emit('first');
    emit('rail');
  } catch { /* the whole quotes are on their way */ }
}

let details = null;
export const settled = () => details;      // done with everything the dashboard asks for
async function loadDetails() {
  const signals = loadSignals();
  try {
    S.details = await api.post('/api/ticker-details', { tickers: S.watchlist.map((t) => t.symbol).filter(validSymbol) });
    emit('details');
  } catch { /* extras, the page works without them */ }
  await signals;
}

// Signal badges on the dashboard, from the prices the refresh just fetched
async function loadSignals() {
  if (suggestionsFresh() || S.provider?.provider !== 'ok') return;
  try {
    const had = S.suggestions, key = listKey(), r = await api.get('/api/suggestions');
    // Null means the profile or the list changed while this was on its way
    if (S.suggestions === had) { setSuggestions(r, key); emit('suggestions'); }
  } catch { /* the Signals page says what went wrong */ }
}

export async function loadStatus() {
  try { S.provider = await api.get('/api/data-status'); } catch (e) { if (e.status !== 404) S.provider = { ...S.provider }; }
  emit('rail');
  emit('provider');
}
onProviderProblem((code, message) => {
  S.provider = { ...S.provider, provider: code === 'rate_limited' ? 'rate_limited' : 'down', message };
  emit('rail');
});

function pulse(before) {
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  $$('[data-pulse]').forEach((el) => {
    const old = before[el.dataset.pulse], now = S.quotes[el.dataset.pulse]?.price;
    if (old == null || now == null || old === now) return;
    const cls = now > old ? 'pulse-up' : 'pulse-down';
    el.classList.add(cls);
    setTimeout(() => el.classList.remove(cls), 900);
  });
}

// Countdown. Goes by the clock, because browsers slow timers down in background tabs.
let due = 0, timer = null;
const every = () => (Number(S.preferences.interval) || 300) * 1000;
const again = () => { due = Date.now() + every(); };
export function startAutoRefresh() {
  clearInterval(timer);
  if (!S.watchlist.length) { emit('countdown', ''); return; }
  again();
  const tick = () => {
    const left = Math.max(0, Math.round((due - Date.now()) / 1000));
    emit('countdown', left >= 60 ? `${Math.floor(left / 60)}m ${String(left % 60).padStart(2, '0')}s` : `${left}s`);
    if (left <= 0) { again(); refreshQuotes({ quiet: true }); }
  };
  tick();
  timer = setInterval(tick, 1000);
}
export const stopAutoRefresh = () => clearInterval(timer);
document.addEventListener('visibilitychange', () => { if (!document.hidden && timer && due && Date.now() >= due && document.body.classList.contains('has-shell')) { again(); refreshQuotes({ quiet: true }); } });

function checkAlerts() {
  for (const t of S.watchlist) {
    const q = S.quotes[t.symbol];
    if (!t.alert_price || !q || q.error || q.stale) continue;
    const hit = t.alert_direction === 'below' ? q.price <= t.alert_price : q.price >= t.alert_price;
    if (hit && !S.triggered.has(t.symbol)) {
      S.triggered.add(t.symbol);
      const msg = `${t.symbol} is ${t.alert_direction} ${price(t.alert_price)}, now ${price(q.price)}`;
      notify(`${t.symbol} alert`, msg);
      toast(msg, 'ok');
    } else if (!hit) S.triggered.delete(t.symbol);
  }
}
export function notify(title, body) {
  if (!('Notification' in window) || Notification.permission !== 'granted') return;
  try { new Notification(title, { body, icon: '/icon.svg' }); } catch {
    // Android only allows them from the service worker
    navigator.serviceWorker?.ready.then((r) => r.showNotification(title, { body, icon: '/icon.svg' })).catch(() => {});
  }
}

// Bell
export async function pollAlerts() {
  try {
    S.alertEvents = await api.get('/api/alerts/events');
    paintBell();
  } catch { /* next poll */ }
}
export function paintBell() {
  const b = $('#notif-btn');
  if (!b) return;
  const n = S.alertEvents.length;
  b.querySelector('.badge')?.remove();
  if (n) {
    const s = document.createElement('span');
    s.className = 'badge';
    s.id = 'alert-badge';
    s.textContent = n > 99 ? '99+' : n;
    b.append(s);
  }
  b.setAttribute('aria-label', n ? `Alerts, ${n} new` : 'Alerts');
  b.title = S.alertEvents.slice(0, 8).map((e) => `${e.symbol} went ${e.direction} ${price(e.threshold)}, was ${price(e.price)}`).join('\n');
}
