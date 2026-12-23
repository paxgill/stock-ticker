// Quick find: tickers, pages and actions

import { $, html, on, render } from '../core/dom.js';
import { S, cleanSymbol, emit, find } from '../core/state.js';
import { dialog, toast } from '../core/ui.js';
import { VIEWS, show, toggleTheme } from '../shell.js';
import { addTicker } from '../views/dashboard.js';
import { refreshQuotes } from '../refresh.js';
import { openChart } from './chart.js';
import { openSizing } from './sizing.js';
import { openLogTrade } from './trade.js';

const press = (name, data = {}) => { const b = document.createElement('button'); b.dataset.click = name; Object.assign(b.dataset, data); b.hidden = true; document.body.append(b); b.click(); b.remove(); };
const actions = () => [
  ...VIEWS.map((v, i) => ({ name: v.name, hint: 'Page', words: v.alias, key: i + 1, run: () => show(v.key) })),
  { name: 'Refresh prices', hint: 'Action', key: 'r', run: () => refreshQuotes() },
  { name: 'Compare tickers', hint: 'Action', words: 'versus chart', run: () => press('openCompare') },
  { name: 'Position size', hint: 'Action', words: 'calculator risk shares', run: () => openSizing() },
  { name: 'Log trade', hint: 'Action', words: 'journal buy sell', run: () => openLogTrade() },
  { name: 'Import tickers', hint: 'Action', words: 'csv paste list', run: () => press('importWatchlist') },
  { name: 'Alerts', hint: 'Action', words: 'bell notifications', run: () => press('openAlerts') },
  { name: 'Settings', hint: 'Action', words: 'preferences', run: () => press('openSettings') },
  { name: 'Profiles', hint: 'Settings', words: 'strategy weights preset quiz', run: () => press('openSettings', { tab: 'profiles' }) },
  { name: 'Webhook and price alerts', hint: 'Settings', words: 'discord slack', run: () => press('openSettings', { tab: 'alerts' }) },
  { name: 'Backup and restore', hint: 'Settings', words: 'export import data reset', run: () => press('openSettings', { tab: 'data' }) },
  { name: 'Switch light and dark', hint: 'Action', words: 'theme', key: 't', run: () => toggleTheme() },
  { name: 'iPhone widget', hint: 'Action', words: 'ios scriptable', run: () => press('openWidget') },
  { name: 'Keyboard shortcuts', hint: 'Help', words: 'keys', key: '?', run: () => openShortcuts() },
];

let items = [], at = 0;
export function openPalette() {
  if ($('#palette')) return;
  dialog('palette', { title: 'Find', size: 'palette', body: html`<label class="sr" for="palette-in">Find a ticker or command</label><input id="palette-in" data-input="palette" placeholder="Ticker, page or action" autocomplete="off" spellcheck="false" autocapitalize="off" role="combobox" aria-expanded="true" aria-controls="palette-list" aria-autocomplete="list" autofocus>
    <ul id="palette-list" role="listbox" aria-label="Results"></ul><p class="fine">Arrow keys to move, Enter to open, Esc to close.</p>` });
  search('');
}
function search(raw) {
  const q = raw.trim().toLowerCase(), sym = cleanSymbol(raw);
  const rank = (a) => { const n = a.name.toLowerCase(); return n.startsWith(q) ? 0 : n.includes(q) ? 1 : `${a.words || ''} ${a.hint}`.toLowerCase().includes(q) ? 2 : 9; };
  const held = [...new Map([...S.watchlist, ...S.portfolio].map((t) => [t.symbol, t])).values()].filter((t) => !q || t.symbol.toLowerCase().startsWith(q) || (t.name || '').toLowerCase().includes(q))
    .slice(0, q ? 6 : 5).map((t) => ({ name: t.symbol, hint: t.name && t.name !== t.symbol ? t.name : 'Chart', run: () => openChart(t.symbol) }));
  const acts = actions().map((a) => ({ a, r: q ? rank(a) : 1 })).filter((x) => x.r < 9).sort((x, y) => x.r - y.r).map((x) => x.a);
  items = [...held, ...acts];
  if (q && /^[A-Z][A-Z0-9.\-]{0,7}$|^\^[A-Z]+$/.test(sym) && raw.trim().length === sym.length && !find(sym)) {
    items.push({ name: `Chart ${sym}`, hint: 'Look up', run: () => openChart(sym) }, { name: `Add ${sym} to the watchlist`, hint: 'Add', run: async () => { try { if (await addTicker(sym)) { toast(`${sym} added.`, 'ok'); emit('watchlist'); refreshQuotes({ quiet: true }); } } catch (e) { toast(e.message, 'error'); } } });
  }
  at = 0;
  draw();
}
function draw() {
  render('#palette-list', items.length ? html`${items.map((x, i) => html`<li role="option" id="pal-${i}" aria-selected="${i === at ? 'true' : 'false'}" data-click="paletteGo" data-i="${i}"><b>${x.name}</b><span>${x.hint}</span>${x.key ? html`<kbd>${x.key}</kbd>` : ''}</li>`)}` : html`<li><span>Nothing matches. Type a ticker such as KO.</span></li>`);
  $('#palette-in').setAttribute('aria-activedescendant', items.length ? `pal-${at}` : '');
  $(`#pal-${at}`)?.scrollIntoView({ block: 'nearest' });
}
function run(i) { const x = items[i]; if (!x) return; $('#palette').close(); setTimeout(() => x.run(), 0); }
on('input', { palette: (el) => search(el.value) });
on('click', { paletteGo: (el) => run(Number(el.dataset.i)) });
document.addEventListener('keydown', (e) => {
  if (e.target.id !== 'palette-in') return;
  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); if (items.length) { at = (at + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length; draw(); } }
  else if (e.key === 'Enter') { e.preventDefault(); run(at); }
});

export function openShortcuts() {
  dialog('shortcuts-modal', { title: 'Keyboard shortcuts', size: 'dlg-s', body: html`<table class="tbl">${[['/', 'Find a ticker or command (also Ctrl or Cmd K)'], ...VIEWS.map((v, i) => [i + 1, v.name]), ['r', 'Refresh prices'], ['a', 'Add a ticker'], ['t', 'Switch light and dark'], ['?', 'This list'], ['Esc', 'Close a dialog']].map(([k, t]) => html`<tr><td style="width:60px"><kbd>${k}</kbd></td><td class="l">${t}</td></tr>`)}</table>` });
}
