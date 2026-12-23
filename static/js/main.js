import { api, onAuthRequired } from './core/api.js';
import { $, html, on, render } from './core/dom.js';
import { S, listen, loadPreferences, loadProfiles, loadWatchlist, loadPortfolio } from './core/state.js';
import { failed, toast } from './core/ui.js';
import { VIEWS, fromHash, mountShell, registerView, show, toggleTheme } from './shell.js';
import { pollAlerts, refreshQuotes, startAutoRefresh, stopAutoRefresh } from './refresh.js';
import { openPalette, openShortcuts } from './dialogs/palette.js';
import { showLogin } from './views/login.js';
import { showOnboarding } from './views/onboarding.js';
import * as dashboard from './views/dashboard.js';
import * as signals from './views/signals.js';
import * as heatmap from './views/heatmap.js';
import * as correlation from './views/correlation.js';
import * as portfolio from './views/portfolio.js';
import * as journal from './views/journal.js';
import * as backtest from './views/backtest.js';
import * as scoreboard from './views/scoreboard.js';
import * as options from './views/options.js';
import './dialogs/alerts.js';
import './dialogs/settings.js';
import './dialogs/widget.js';

for (const [key, view] of Object.entries({ dashboard, signals, heatmap, correlation, portfolio, journal, backtest, scoreboard, optsig: options })) registerView(key, view);

const soft = (p) => p.catch(() => null);

async function boot() {
  try {
    S.session = await api.get('/api/session');
  } catch (e) {
    // Older servers have no login. Anything else means the server is not there.
    if (e.status !== 404) { bootError(e); return; }
  }
  if (S.session.auth_required && !S.session.authenticated) { showLogin(boot); return; }
  try {
    // Without the watchlist we cannot tell a new user from a broken server, so stop here instead of showing setup
    await loadWatchlist();
  } catch (e) { if (e.code !== 'auth_required') bootError(e); return; }
  await Promise.all([
    soft(loadPreferences()), soft(loadProfiles()), soft(loadPortfolio()),
    soft(api.get('/api/strategies/presets').then((r) => { S.strategyPresets = r.strategies || []; })),
    soft(api.get('/api/presets').then((r) => { S.researchPresets = r; })),
    soft(api.get('/api/ai/status').then((r) => { S.aiEnabled = !!r.enabled; })),
  ]);
  await migrateOldState();
  if (S.watchlist.length) enter(); else showOnboarding(enter);
}

function bootError(e) {
  document.body.classList.remove('has-shell');
  render('#app', html`<div class="boot-error">${failed(e, 'reboot')}</div>`);
}

let polling = null;
function enter() {
  mountShell();
  fromHash();
  refreshQuotes();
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

on('click', { reboot: () => boot(), openShortcuts: () => openShortcuts(), openPalette: () => openPalette() });
let atLogin = false;
onAuthRequired(() => {
  if (atLogin) return;
  atLogin = true;
  stopAutoRefresh();
  document.querySelectorAll('dialog[open]').forEach((d) => d.close());
  S.session = { auth_required: true, authenticated: false };
  showLogin(() => { atLogin = false; boot(); });
});
listen('restart', () => { stopAutoRefresh(); clearInterval(polling); showOnboarding(enter); });

document.addEventListener('keydown', (e) => {
  if (!document.body.classList.contains('has-shell') || e.defaultPrevented) return;
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); openPalette(); return; }
  if (e.metaKey || e.ctrlKey || e.altKey || document.querySelector('dialog[open]')) return;
  if (e.target.closest?.('input, textarea, select, [contenteditable]')) return;
  if (e.key >= '1' && e.key <= '9') { const v = VIEWS[e.key - 1]; if (v) show(v.key); }
  else if (e.key === 'r') { refreshQuotes(); toast('Refreshing prices'); }
  else if (e.key === 'a') { e.preventDefault(); show('dashboard'); requestAnimationFrame(() => setTimeout(() => $('#dash-ticker-input')?.focus(), 30)); }
  else if (e.key === 't') toggleTheme();
  else if (e.key === '/') { e.preventDefault(); openPalette(); }
  else if (e.key === '?') openShortcuts();
});

if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
window.addEventListener('online', () => refreshQuotes({ quiet: true }));
boot();
