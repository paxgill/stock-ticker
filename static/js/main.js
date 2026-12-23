import { api, onAuthRequired } from './core/api.js';
import { $, html, on, onMissing, render } from './core/dom.js';
import { S, listen, loadPreferences, loadProfiles, loadWatchlist, loadPortfolio } from './core/state.js';
import { failed, toast } from './core/ui.js';
import { VIEWS, fromHash, mountShell, registerView, show, toggleTheme } from './shell.js';
import { loadSaved, pollAlerts, refreshQuotes, settled, startAutoRefresh, stopAutoRefresh } from './refresh.js';
import { code, rest } from './core/later.js';
import { warmPlotly } from './core/charts.js';
import * as dashboard from './views/dashboard.js';

registerView('dashboard', dashboard);
onMissing(rest);

const soft = (p) => p.catch(() => null);

async function boot() {
  try {
    S.session = await api.get('/api/session');
  } catch (e) {
    // Older servers have no login. Anything else means the server is not there.
    if (e.status !== 404) { bootError(e); return; }
  }
  if (S.session.auth_required && !S.session.authenticated) { login(); return; }
  try {
    // Without the watchlist we cannot tell a new user from a broken server, so stop here instead of showing setup
    await loadWatchlist();
  } catch (e) { if (e.code !== 'auth_required') bootError(e); return; }
  await Promise.all([
    soft(loadPreferences()), soft(loadProfiles()), soft(loadPortfolio()),
    soft(loadSaved()),
    soft(api.get('/api/ai/status').then((r) => { S.aiEnabled = !!r.enabled; })),
  ]);
  await migrateOldState();
  if (S.watchlist.length) enter(); else (await rest()).showOnboarding(enter);
}

function bootError(e) {
  document.body.classList.remove('has-shell');
  render('#app', html`<div class="boot-error">${failed(e, 'reboot')}</div>`);
}

let polling = null;
function enter() {
  mountShell();
  fromHash();
  // The rest of the code comes once the first prices are here, or shortly if they take long
  const prices = refreshQuotes();
  Promise.race([prices, new Promise((r) => setTimeout(r, 1500))]).then(rest).catch(() => {});
  // The chart library is big, so it waits until nothing else is loading
  prices.then(settled).then(rest).then(() => (window.requestIdleCallback || setTimeout)(warmPlotly)).catch(() => {});
  startAutoRefresh();
  pollAlerts();
  clearInterval(polling);
  polling = setInterval(pollAlerts, 60000);
}

// Watchlists from before there was a database
async function migrateOldState() {
  if (S.watchlist.length) return;
  let old;
  try { old = JSON.parse(localStorage.getItem('terminal_state') || 'null'); } catch { return; }
  if (!old?.tickers?.length) return;
  try {
    for (const t of old.tickers) {
      const symbol = typeof t === 'string' ? t : t?.symbol;
      if (symbol) await api.post('/api/watchlist', { symbol, name: t.name || '' }).catch((e) => { if (e.status < 400 || e.status >= 500) throw e; });
    }
    for (const [sym, a] of Object.entries(old.alerts || {})) {
      if (a?.price > 0) await api.put(`/api/watchlist/${encodeURIComponent(sym)}`, { alert_direction: a.direction === 'below' ? 'below' : 'above', alert_price: Number(a.price) }).catch(() => {});
    }
    const interval = ['60', '300', '900'].includes(String(old.interval)) ? String(old.interval) : '300';
    const density = old.density === 'expanded' ? 'expanded' : 'compact';
    await api.put('/api/preferences', { interval, density });
    S.preferences = { ...S.preferences, interval, density };
    await loadWatchlist();
    localStorage.removeItem('terminal_state');
    toast('Moved your old watchlist into the database.', 'ok');
  } catch (e) { console.warn('Could not move the old watchlist yet:', e.message); }
}

on('click', { reboot: () => boot() });
const palette = () => rest().then((r) => r.openPalette(), () => {});
let atLogin = false;
function login() {
  if (atLogin) return;
  atLogin = true;
  code().then((r) => r.showLogin(() => { atLogin = false; boot(); }), (e) => { atLogin = false; bootError(e); });
}
onAuthRequired(() => {
  if (atLogin) return;
  stopAutoRefresh();
  document.querySelectorAll('dialog[open]').forEach((d) => d.close());
  S.session = { auth_required: true, authenticated: false };
  login();
});
listen('restart', () => { stopAutoRefresh(); clearInterval(polling); rest().then((r) => r.showOnboarding(enter)); });

document.addEventListener('keydown', (e) => {
  if (!document.body.classList.contains('has-shell') || e.defaultPrevented) return;
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); palette(); return; }
  if (e.metaKey || e.ctrlKey || e.altKey || document.querySelector('dialog[open]')) return;
  if (e.target.closest?.('input, textarea, select, [contenteditable]')) return;
  if (e.key >= '1' && e.key <= '9') { const v = VIEWS[e.key - 1]; if (v) show(v.key); }
  else if (e.key === 'r') { refreshQuotes(); toast('Refreshing prices'); }
  else if (e.key === 'a') { e.preventDefault(); show('dashboard'); requestAnimationFrame(() => setTimeout(() => $('#dash-ticker-input')?.focus(), 30)); }
  else if (e.key === 't') toggleTheme();
  else if (e.key === '/') { e.preventDefault(); palette(); }
  else if (e.key === '?') rest().then((r) => r.openShortcuts(), () => {});
});

if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
window.addEventListener('online', () => refreshQuotes({ quiet: true }));
boot();
