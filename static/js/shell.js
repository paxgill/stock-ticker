// Masthead, navigation, status line, theme and view switching
import { $, $$, html, on, render } from './core/dom.js';
import { S, listen } from './core/state.js';
import { ago, arrow, marketSession, nyClock, signedPct, tone } from './core/format.js';
import { failed, icon, loading } from './core/ui.js';
import { retheme } from './core/charts.js';
import { hide as hideTerm } from './core/glossary.js';
import { rest } from './core/later.js';

// Order matters: position + 1 is the keyboard shortcut
export const VIEWS = [
  { key: 'dashboard', name: 'Dashboard', group: 'watch', alias: 'watchlist prices home' },
  { key: 'signals', name: 'Signals', group: 'watch', alias: 'buy sell hold' },
  { key: 'heatmap', name: 'Sector heatmap', group: 'market', short: 'Sectors', alias: 'sectors etf market' },
  { key: 'correlation', name: 'Correlation', group: 'market', alias: 'matrix together' },
  { key: 'portfolio', name: 'Portfolio', group: 'money', alias: 'holdings risk positions' },
  { key: 'journal', name: 'Journal', group: 'money', alias: 'trades log profit' },
  { key: 'backtest', name: 'Backtest', group: 'evidence', alias: 'simulate momentum basket' },
  { key: 'scoreboard', name: 'Scoreboard', group: 'evidence', alias: 'accuracy ic history' },
  { key: 'optsig', name: 'Options ideas', group: 'options', short: 'Options', alias: 'opt signals strategy' },
];
const GROUPS = [
  ['watch', 'Watch', 'watch'], ['market', 'Market', 'market'], ['money', 'My money', 'money'],
  ['evidence', 'Evidence', 'test'], ['options', 'Options', 'options'],
];
const inGroup = (g) => VIEWS.filter((v) => v.group === g);
const lastInGroup = {};
const mounted = {};
export const registerView = (key, view) => { mounted[key] = view; };

export function mountShell() {
  render('#app', html`
    <header class="mast no-print">
      <a class="brand" href="#dashboard" aria-label="PG Stock Analysis, go to the dashboard"><svg viewBox="0 0 64 64" width="26" height="26" aria-hidden="true"><rect x="5" y="5" width="54" height="54" rx="4" fill="none" stroke="currentColor" stroke-width="4"/><path d="M15 43l11-14 8 7 15-19" fill="none" stroke="currentColor" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round"/></svg><span>PG Stock Analysis</span></a>
      <button type="button" class="finder" data-click="openPalette">${icon('search', 16)}<span>Find a ticker or command</span><kbd>/</kbd></button>
      <div class="mast-tools">
        <button type="button" class="btn-icon finder-s" data-click="openPalette" aria-label="Find a ticker or command">${icon('search')}</button>
        <button type="button" class="btn-icon" id="notif-btn" data-click="openAlerts" aria-label="Alerts">${icon('bell')}</button>
        <button type="button" class="btn-icon" id="theme-toggle-btn" data-click="toggleTheme"></button>
        <button type="button" class="btn-icon" data-click="openSettings" aria-label="Settings">${icon('gear')}</button>
      </div>
    </header>
    <nav class="index no-print" aria-label="Main">
      ${GROUPS.map(([g, name]) => html`<section><h2>${name}</h2><ul>${inGroup(g).map((v) => html`
        <li><a class="tab-btn" href="#${v.key}" data-tab="${v.key}"><span>${v.name}</span><i></i><kbd>${VIEWS.indexOf(v) + 1}</kbd></a></li>`)}</ul></section>`)}
      <section class="index-tools"><h2>Tools</h2><ul>
        <li><button type="button" data-click="openCompare">Compare tickers</button></li>
        <li><button type="button" data-click="openSizing">Position size</button></li>
        <li><button type="button" data-click="openWidget">iPhone widget</button></li>
        <li><button type="button" data-click="openShortcuts">Keyboard shortcuts</button></li></ul></section>
    </nav>
    <div class="rail no-print" id="status-rail" aria-label="Market status">
      <span class="rail-session" id="rail-session"></span><span id="rail-clock"></span><span class="rail-indices" id="rail-indices"></span>
      <span class="rail-gap"></span><span id="rail-provider"></span><span id="rail-refresh"></span><span id="rail-profile"></span>
    </div>
    <div class="subnav no-print" id="subnav"></div>
    <main id="main" tabindex="-1">${VIEWS.map((v) => html`<section class="view" id="view-${v.key}" aria-label="${v.name}" hidden></section>`)}</main>
    <nav class="dock no-print" aria-label="Sections">${GROUPS.map(([g, name, ic]) => html`<button type="button" data-click="openGroup" data-group="${g}">${icon(ic, 22)}<span>${name}</span></button>`)}</nav>`);
  document.body.classList.add('has-shell');
  paintThemeButton();
  updateRail();
  lastIdx = null;
  updateIndices();
  if (started) return;
  started = true;
  setInterval(updateRail, 1000);
  window.addEventListener('hashchange', () => {
    if (!$('#status-rail')) return;
    const open = $$('dialog[open]');
    // Back closes an open dialog first and stays on the page
    if (open.length && location.hash.slice(1) !== S.view) {
      open.reverse().forEach((d) => d.close());
      history.pushState(null, '', `#${S.view}`);
      return;
    }
    fromHash();
  });
}
let started = false, lastIdx = null;

export function fromHash() {
  const key = location.hash.slice(1);
  show(VIEWS.some((v) => v.key === key) ? key : 'dashboard', { push: false });
}

export function show(key, { push = true } = {}) {
  const v = VIEWS.find((x) => x.key === key);
  if (!v) return;
  if (push && location.hash !== `#${key}`) { location.hash = key; return; }
  hideTerm();
  const changed = S.view !== key || $(`#view-${key}`).hidden;
  S.view = key;
  lastInGroup[v.group] = key;
  $$('.view').forEach((el) => { el.hidden = el.id !== `view-${key}`; });
  $$('.tab-btn').forEach((a) => { if (a.dataset.tab === key) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
  $$('.dock button').forEach((b) => { if (b.dataset.group === v.group) b.setAttribute('aria-current', 'true'); else b.removeAttribute('aria-current'); });
  const mates = inGroup(v.group);
  render('#subnav', mates.length > 1 ? html`<div class="seg seg-wide" role="group" aria-label="Pages in this section">${mates.map((m) => html`<button type="button" data-click="openView" data-view="${m.key}" aria-pressed="${m.key === key ? 'true' : 'false'}">${m.name}</button>`)}</div>` : html``);
  $('#subnav').hidden = mates.length < 2;
  document.title = `${v.name} | PG Stock Analysis`;
  if (mounted[key]) mounted[key].show($(`#view-${key}`)); else open(key);
  if (changed) window.scrollTo(0, 0);
}
// Its code is still on the way
async function open(key) {
  const el = $(`#view-${key}`);
  render(el, loading('Opening'));
  try { await rest(); } catch { if (S.view === key) render(el, failed({ message: 'This page could not be loaded. Check that the app is running.' }, 'retryView', { arg: key })); return; }
  if (S.view === key && el.isConnected) mounted[key].show(el);
}
export const redraw = (key) => { if (S.view === key) mounted[key]?.show?.($(`#view-${key}`)); };

on('click', {
  openGroup: (el) => show(lastInGroup[el.dataset.group] || inGroup(el.dataset.group)[0].key),
  openView: (el) => show(el.dataset.view),
  retryView: (el) => show(el.dataset.arg, { push: false }),
  toggleTheme: () => toggleTheme(),
});

export function toggleTheme() {
  const next = document.documentElement.dataset.theme === 'light' ? 'dark' : 'light';
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem('pg_theme', next); } catch { /* private mode */ }
  paintThemeButton();
  retheme();
}
function paintThemeButton() {
  const light = document.documentElement.dataset.theme === 'light';
  const b = $('#theme-toggle-btn');
  if (b) { render(b, icon(light ? 'sun' : 'moon')); b.setAttribute('aria-label', light ? 'Switch to the dark theme' : 'Switch to the light theme'); }
  $('meta[name=theme-color]').content = light ? '#E9E6DD' : '#0D1420';
}

const set = (id, text) => { const el = document.getElementById(id); if (el && el.textContent !== text) el.textContent = text; };

export function updateRail() {
  const ses = marketSession();
  const r = $('#rail-session');
  if (!r) return;
  r.dataset.key = ses.key;
  set('rail-session', ses.label);
  set('rail-clock', `${nyClock()} New York`);
  set('rail-profile', S.activeProfile ? `Profile: ${S.activeProfile.name}` : 'No profile');
  const every = Number(S.preferences.interval || 300), old = S.lastQuotes && Date.now() - S.lastQuotes > every * 1000;
  if (S.firstAt) { document.documentElement.dataset.fresh = 'fresh'; set('rail-refresh', `Prices ${ago(S.firstAt)}, loading the rest`); return; }
  const age = S.lastQuotes ? (Date.now() - S.lastQuotes) / 1000 : null;
  const quotesStale = Object.values(S.quotes).some((q) => q?.stale);
  // Live figures glow when new, fade as they age and go grey when stale
  document.documentElement.dataset.fresh = quotesStale || (age !== null && age > every + 30) ? 'stale' : age !== null && age < 45 ? 'fresh' : 'aging';
  set('rail-refresh', !S.watchlist.length ? '' : quotesStale && !S.saved ? 'Showing saved prices' : age === null ? (S.provider?.provider && S.provider.provider !== 'ok' ? 'No prices yet' : 'Getting prices') : `Prices ${ago(S.lastQuotes)}${S.saved && old ? ', updating' : ''}`);
  const p = S.provider?.provider;
  set('rail-provider', p === 'rate_limited' ? 'Yahoo is limiting requests' : p === 'down' ? 'Price provider down' : '');
}
export function updateIndices() {
  const x = S.marketSummary?.indices;
  if (!x || x === lastIdx) return;
  lastIdx = x;
  render('#rail-indices', html`${[['^GSPC', 'S&P'], ['^IXIC', 'Nasdaq'], ['^DJI', 'Dow']].filter(([s]) => x[s]).map(([s, n]) => html`<span>${n} <b class="${tone(x[s].pct)}"><span aria-hidden="true">${arrow(x[s].pct)}</span>${signedPct(x[s].pct, 2)}</b></span>`)}`);
}
listen('indices', updateIndices);
listen('rail', updateRail);
listen('go', show);
