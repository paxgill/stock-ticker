import { api, seg } from '../core/api.js';
import { $, $$, html, on, render, twin } from '../core/dom.js';
import { S, cleanSymbol, emit, find, listen, store, suggestionFor } from '../core/state.js';
import { dec, isNum, marketSession, move, pct, signedMoney, signedPct, tone, price } from '../core/format.js';
import { term } from '../core/glossary.js';
import { aiBlock, aiWait, prose } from '../core/ai.js';
import { busy, empty, failed, icon, notice, segmented, signalBadge, toast } from '../core/ui.js';
import { small } from '../core/charts.js';
import { attention, rememberSignals, shown, when } from './attention.js';
import { redraw } from '../shell.js';
import { refreshQuotes, startAutoRefresh } from '../refresh.js';
import { rest } from '../core/later.js';

const SORTS = [['mine', 'My order'], ['move', 'Biggest move'], ['gain', 'Best today'], ['loss', 'Worst today'], ['score', 'Highest score'], ['az', 'A to Z']];
const sortBy = () => store.get('pg_sort', 'mine');
// A phone starts with the list, because eight cards are four screens. It keeps its own choice.
const layout = () => (small() ? store.get('pg_phone_view', 'list') : S.preferences.density === 'expanded' ? 'list' : 'cards');
let lookOpen = false;

let built = false;
export function show(el) {
  if (!built || !el.firstChild) {
    built = true;
    render(el, html`
      <h1 class="sr">Dashboard</h1>
      <div class="top"><div id="look"></div><div id="brief"></div></div><div id="ask"></div><div id="dash-prefix"></div>
      <div class="toolbar">
        <form class="adder" data-submit="addTicker"><label class="sr" for="dash-ticker-input">Add a ticker</label>
          <input id="dash-ticker-input" class="sym-in" name="symbol" placeholder="Add a ticker" autocomplete="off" autocapitalize="characters" spellcheck="false" maxlength="16"><button class="btn">${icon('plus', 16)} Add</button></form>
        <button type="button" class="btn wide-only" data-click="importWatchlist">Import list</button>
        <button type="button" class="btn wide-only" data-click="openCompare">Compare</button>
        ${window.electronAPI ? html`<span class="row"><button type="button" class="btn" data-click="eCompact">Compact</button><button type="button" class="btn" data-click="eFull">Full</button><button type="button" class="btn" data-click="eTop" id="aot-btn" aria-pressed="false">Always on top</button></span>` : ''}
        <span class="gap"></span><span class="count" id="countdown" title="Time until the next refresh"></span>
        <span id="view-pick"></span>
        <label class="sr" for="sort-pick">Sort by</label><select id="sort-pick" data-change="sortList">${SORTS.map(([k, n]) => html`<option value="${k}" ${sortBy() === k ? 'selected' : ''}>${n}</option>`)}</select>
        <button type="button" class="btn" data-click="refreshNow" id="refresh-now" aria-label="Refresh">${icon('refresh', 16)}<span class="wide-only">Refresh</span></button>
      </div>
      <div id="dashboard-content"></div>
      <div class="row phone-only list-foot"><button type="button" class="btn" data-click="importWatchlist">Import list</button><button type="button" class="btn" data-click="openCompare">Compare</button></div>`);
    if (window.electronAPI?.isAlwaysOnTop) window.electronAPI.isAlwaysOnTop().then((v) => $('#aot-btn')?.setAttribute('aria-pressed', !!v)).catch(() => {});
  }
  drawAsk();
  draw();
  loadBrief();
}

// Market summary
let briefAt = 0;
async function loadBrief() {
  if (S.marketSummary) drawBrief();
  if (S.marketSummary && Date.now() - briefAt < 300000) return;
  try {
    S.marketSummary = await api.get('/api/market-summary');
    briefAt = Date.now();
    emit('indices');
    drawBrief();
    if (S.aiEnabled) loadAiBrief(false);
  } catch { if (!S.marketSummary) $('#brief')?.replaceChildren(); }
}
let aiBrief = null;
function drawBrief() {
  if (!$('#brief')) return;
  const m = S.marketSummary, x = m?.indices || {};
  const cells = [['^GSPC', 'S&P 500'], ['^IXIC', 'Nasdaq'], ['^DJI', 'Dow']].filter(([s]) => x[s]);
  if (!cells.length && !aiBrief) { $('#brief')?.replaceChildren(); return; }
  render('#brief', html`<div class="brief">
    ${cells.length ? html`<dl>${cells.map(([s, n]) => html`<div><dt>${n}</dt><dd><span class="live">${dec(x[s].price, x[s].price >= 10000 ? 0 : 2)}</span><small>${move(x[s].pct, signedPct(x[s].pct, 2))}</small></dd></div>`)}</dl>` : html`<div></div>`}
    <details class="brief-text" ${small() && !aiBrief ? '' : 'open'}><summary><h2>${aiBrief ? 'Morning briefing' : 'The market today'}</h2></summary><div id="brief-body">${aiBrief ? aiBlock(prose(aiBrief), 'briefAgain') : html`<p>${m.summary}</p>`}</div></details></div>`);
}
async function loadAiBrief(force) {
  try {
    const r = await api.get(`/api/ai/briefing${force ? '?force=1' : ''}`);
    if (r.enabled && r.summary) { aiBrief = r.summary; drawBrief(); }
  } catch { /* the plain summary stays */ }
}

// Ask Claude
function drawAsk() {
  const el = $('#ask');
  if (!S.aiEnabled) { el.replaceChildren(); return; }
  if (el.firstChild) return;
  render(el, html`<form class="ask" data-submit="askClaude"><label class="sr" for="ai-query-input">Ask Claude about your watchlist</label>
    <input id="ai-query-input" name="q" placeholder="Ask Claude: which of my stocks are oversold in an uptrend?"><button class="btn">Ask</button></form><div id="ai-query-result" aria-live="polite"></div>`);
}
async function ask(q) {
  if (!q) return;
  const out = $('#ai-query-result');
  render(out, aiWait('Claude is checking your watchlist'));
  try {
    const r = await api.post('/api/ai/watchlist-query', { query: q });
    if (!r.enabled) { out.replaceChildren(); return; }
    const m = r.result?.matches || [];
    render(out, aiBlock(m.length ? html`<h3>Matches for “${q}”</h3><ul class="bul">${m.map((x) => html`<li><button type="button" class="sym-btn" data-click="chart" data-sym="${x.symbol}">${x.symbol}</button> ${x.reason}</li>`)}</ul><p class="fine">${r.result.disclaimer}</p>` : html`<p>Nothing on your watchlist matches that.</p>`));
  } catch (e) { render(out, html`<p class="muted">Claude could not be reached. ${e.message}</p>`); }
}

// Usually the whole market misses the same day, so say it once
function gapNote(qs) {
  const with_ = qs.filter((q) => q?.note), notes = [...new Set(with_.map((q) => q.note))];
  return notes.map((n) => notice(html`${n}${with_.length < qs.length ? ` (${with_.filter((q) => q.note === n).map((q) => q.symbol).join(', ')})` : ''} The prices and today's changes are right.`, 'warn'));
}
const KEYS = {
  move: (t) => -Math.abs(shown(t.symbol)?.pct_change ?? 0), gain: (t) => -(shown(t.symbol)?.pct_change ?? -1e9), loss: (t) => shown(t.symbol)?.pct_change ?? 1e9,
  score: (t) => -(suggestionFor(t.symbol)?.confidence ?? -1), az: (t) => t.symbol,
};
function visible() {
  const list = S.tagFilter ? S.watchlist.filter((t) => (t.tags || []).includes(S.tagFilter)) : S.watchlist, key = KEYS[sortBy()];
  return key ? [...list].sort((a, b) => { const x = key(a), y = key(b); return x < y ? -1 : x > y ? 1 : 0; }) : list;
}

function draw() {
  if (!$('#dashboard-content')) return;
  const tags = [...new Set(S.watchlist.flatMap((t) => t.tags || []))].sort();
  if (S.tagFilter && !tags.includes(S.tagFilter)) S.tagFilter = null;
  const qs = Object.values(S.quotes);
  const bad = S.provider?.provider && S.provider.provider !== 'ok', none = !qs.some((q) => q && !q.error);
  const trouble = S.provider?.provider === 'rate_limited' ? 'Yahoo is limiting requests right now.' : 'Yahoo Finance is not answering right now.';
  render('#dash-prefix', html`
    ${S.quoteError && !qs.length ? '' : S.quoteError ? notice(html`Could not refresh: ${S.quoteError.message} These are the last prices this page received.`, 'warn') : !S.saved && qs.some((q) => q?.stale) ? notice(html`Showing the last saved prices. ${(S.provider?.message || 'Live data is not available right now.').replace(' Showing the last prices we got.', '')}`, 'warn') : bad ? notice(none ? `${trouble} There are no saved prices yet, so nothing can be shown. The app keeps trying.` : S.provider.message || trouble, 'warn') : ''}
    ${gapNote(qs)}
    ${tags.length ? html`<div class="strip"><span class="lbl">Tags</span>${tags.map((t) => html`<button type="button" class="tag" data-click="tag" data-tag="${t}" aria-pressed="${S.tagFilter === t ? 'true' : 'false'}">${t}</button>`)}${S.tagFilter ? html`<button type="button" class="link" data-click="tag" data-tag="">Show all</button>` : ''}</div>` : ''}`);
  render('#look', attention(lookOpen));
  render('#view-pick', segmented('dashView', [['cards', 'Cards'], ['list', 'List']], layout(), 'Layout'));
  const el = $('#dashboard-content');
  if (!S.watchlist.length) { render(el, empty('Your watchlist is empty', 'Type a ticker in the box above to start following it.')); return; }
  if (S.quoteError && !qs.length) { $('#look').replaceChildren(); render(el, failed(S.quoteError, 'refreshNow')); return; }
  if (layout() === 'list' && !small()) render(el, table()); else drawSlips(el, layout() === 'list' ? line : slip);
}

// A refresh draws a few times in a row. Only cards that look different are replaced, which on a
// phone with a long list is most of the work.
const drawn = new WeakMap();      // card -> its HTML
function drawSlips(el, card) {
  const kind = card === line ? 'lines' : 'slips';
  if (!el.firstElementChild?.matches(`.${kind}`)) render(el, html`<div class="${kind}"></div>`);
  const list = el.firstElementChild, show = visible(), names = new Set(show.map((t) => t.symbol));
  for (const c of [...list.children]) if (!names.has(c.dataset.card)) c.remove();
  const old = new Map([...list.children].map((c) => [c.dataset.card, c]));
  let at = list.firstElementChild;
  for (const t of show) {
    const text = String(card(t)), had = old.get(t.symbol);
    if (had && had === at && drawn.get(had) === text) { at = at.nextElementSibling; continue; }
    const box = document.createElement('template');
    box.innerHTML = text;
    const made = box.content.firstElementChild, focus = had?.contains(document.activeElement) ? document.activeElement : null;
    drawn.set(made, text);
    if (had && had === at) { at = at.nextElementSibling; had.replaceWith(made); } else { list.insertBefore(made, at); had?.remove(); }
    if (focus) twin(focus, made)?.focus({ preventScroll: true });
  }
}
// Almost everything is Active Watch, so only the others say so
const tierTag = (t) => (t.tier && t.tier !== 'Active Watch' ? html`<span class="tag">${t.tier}</span>` : '');

function extHours(x, cur) {
  // The server only sends the one that is current
  const [name, p, c] = marketSession().key === 'open' ? [] : x.pre_price ? ['Pre-market', x.pre_price, x.pre_pct] : ['After hours', x.post_price, x.post_pct];
  return p ? html`<span class="ext">${name} ${price(p, cur)} <span class="${tone(c)}">${signedPct(c, 2)}</span></span>` : '';
}
const fullName = (t, x) => (t.name && t.name !== t.symbol ? t.name : x.name || '');
const rowTools = (sym) => html`
  <button type="button" class="btn-icon" data-click="chart" data-sym="${sym}" aria-label="Chart for ${sym}">${icon('chart', 17)}</button>
  <button type="button" class="btn-icon" data-click="editTicker" data-sym="${sym}" aria-label="Edit tier, tags and notes for ${sym}">${icon('edit', 17)}</button>
  <button type="button" class="btn-icon" data-click="dropTicker" data-sym="${sym}" aria-label="Remove ${sym}">${icon('close', 17)}</button>`;

function slip(t) {
  const q = shown(t.symbol), x = S.details[t.symbol] || {}, s = suggestionFor(t.symbol);
  const head = html`<div class="slip-top"><div><button type="button" class="sym-btn" data-click="chart" data-sym="${t.symbol}">${t.symbol}</button><div class="slip-name">${fullName(t, x)}</div></div>`;
  if (!q || q.error) return html`<article class="slip" data-card="${t.symbol}">${head}</div><p class="${q && S.provider?.provider === 'ok' ? 'down' : 'muted'}">${q ? noPrice(q) : 'Getting the price'}</p><div class="slip-foot"><span class="muted"></span>${rowTools(t.symbol)}</div></article>`;
  const range = isNum(x.high_52w) && isNum(x.low_52w) && x.high_52w > x.low_52w;
  const at = range ? Math.max(0, Math.min(100, ((q.price - x.low_52w) / (x.high_52w - x.low_52w)) * 100)) : 0;
  return html`<article class="slip ${S.triggered.has(t.symbol) ? 'alerting' : ''}" data-card="${t.symbol}">${head}
      <div class="slip-price"><div class="live ${q.stale ? 'stale' : ''}" data-pulse="${t.symbol}">${price(q.price, q.currency)}</div>${move(q.change, html`${signedMoney(q.change, 2, q.currency)} (${signedPct(q.pct_change, 2)})`)}${extHours(x, q.currency)}</div></div>
    <div class="slip-tags">${tierTag(t)}${(t.tags || []).map((g) => html`<span class="tag">${g}</span>`)}
      ${x.days_to_earn != null && x.days_to_earn >= 0 && x.days_to_earn <= 30 ? html`<span class="tag ${x.days_to_earn <= 2 ? 'tag-hot' : ''}">Earnings ${when(x.days_to_earn)}</span>` : ''}
      ${S.triggered.has(t.symbol) ? html`<span class="tag tag-hot">Alert: ${t.alert_direction} ${price(t.alert_price, q.currency)}</span>` : ''}</div>
    ${range ? html`<div class="span52"><div role="img" aria-label="${Math.round(at)}% of the way from the 52-week low to the high"><i style="left:${at}%"></i></div><div><span>${price(x.low_52w, q.currency)}</span>${term('range52', '52 weeks')}<span>${price(x.high_52w, q.currency)}</span></div></div>` : ''}
    <dl class="quad ${q.old ? 'was' : ''}"><div><dt>${term('rsi')}</dt><dd>${rsi(q.rsi)}</dd></div><div><dt>${term('volume')}</dt><dd>${q.volume || '—'}</dd></div>
      <div><dt>${term('ma20')}</dt><dd>${average(q.ma20, q.above_ma20, q.currency)}</dd></div><div><dt>${term('rvol', 'Rel. vol.')}</dt><dd>${rvol(q)}</dd></div>
      <div><dt>${term('ma50')}</dt><dd>${average(q.ma50, q.above_ma50, q.currency)}</dd></div>${isNum(x.short_interest) ? html`<div><dt>${term('shortint', 'Short')}</dt><dd>${short(x.short_interest)}</dd></div>` : ''}</dl>
    <div class="slip-foot">${s ? signalBadge(s.signal, Math.round(s.confidence)) : html`<span class="muted"></span>`}${t.notes ? html`<span class="btn-icon" title="${t.notes}" role="img" aria-label="Note: ${t.notes}">${icon('note', 17)}</span>` : ''}${rowTools(t.symbol)}</div></article>`;
}

// One stock on one line, for phones. The whole line opens the chart, which has everything else.
function line(t) {
  const q = shown(t.symbol), x = S.details[t.symbol] || {}, s = suggestionFor(t.symbol), ok = q && !q.error;
  return html`<article class="line ${S.triggered.has(t.symbol) ? 'alerting' : ''}" data-card="${t.symbol}"><button type="button" data-click="chart" data-sym="${t.symbol}">
    <span><b>${t.symbol}</b><small>${fullName(t, x)}</small></span>
    ${ok ? html`<span class="line-sig">${s ? signalBadge(s.signal) : ''}</span><span class="line-price"><span class="live ${q.stale ? 'stale' : ''}" data-pulse="${t.symbol}">${price(q.price, q.currency)}</span>${move(q.change, signedPct(q.pct_change, 2))}</span>`
    : html`<span class="line-price ${q && S.provider?.provider === 'ok' ? 'down' : 'muted'}">${q ? noPrice(q) : 'Getting the price'}</span>`}</button></article>`;
}
// When Yahoo is the problem the notice above says so once
const noPrice = (q) => (S.provider?.provider !== 'ok' ? 'No price yet' : !q.error || q.error === 'No data' ? 'No price came back for this ticker.' : q.error);
const average = (v, above, cur) => (isNum(v) ? html`<span class="${above ? 'up' : 'down'}" title="Price is ${above ? 'above' : 'below'} this average">${above ? '▲' : '▼'} ${cur && cur !== 'USD' ? dec(v) : price(v)}</span>` : '—');
const rsi = (v) => (isNum(v) ? html`${Math.round(v)}${v < 30 ? html` <span class="up">low</span>` : v > 70 ? html` <span class="down">high</span>` : ''}` : '—');
const rvol = (q) => (isNum(q.rvol) ? html`${dec(q.rvol)}×${q.rvol_tier === 'In Play' ? html` <span class="up">busy</span>` : q.rvol_tier === 'Low' ? ' quiet' : ''}` : '—');
const short = (v) => html`${pct(v * 100)}${v >= 0.3 ? html` <span class="down">very high</span>` : v >= 0.15 ? html` <span class="down">high</span>` : ''}`;

function table() {
  return html`<div class="scroll-x"><table class="tbl stack" id="expanded-table"><thead><tr><th scope="col">Ticker</th><th scope="col">Price</th><th scope="col">Change</th><th scope="col">${term('volume')}</th><th scope="col">${term('rvol', 'Rel. vol.')}</th><th scope="col">${term('rsi')}</th><th scope="col">${term('ma20')}</th><th scope="col">${term('ma50')}</th><th scope="col">Earnings</th><th scope="col">${term('shortint', 'Short')}</th><th scope="col" class="l">Signal</th><th scope="col"><span class="sr">Actions</span></th></tr></thead>
    <tbody>${visible().map((t) => {
      const q = shown(t.symbol), x = S.details[t.symbol] || {}, s = suggestionFor(t.symbol);
      const name = html`<td class="l"><button type="button" class="sym-btn" data-click="chart" data-sym="${t.symbol}" title="${fullName(t, x)}">${t.symbol}</button><small class="roomy">${[fullName(t, x), t.tier === 'Active Watch' ? '' : t.tier].filter(Boolean).join(', ')}</small></td>`;
      if (!q || q.error) return html`<tr data-card="${t.symbol}">${name}<td colspan="10" class="l full ${q ? 'down' : 'muted'}">${q ? noPrice(q) : 'Getting the price'}</td><td class="acts full">${rowTools(t.symbol)}</td></tr>`;
      return html`<tr data-card="${t.symbol}">${name}<td data-l="Price"><span class="live ${q.stale ? 'stale' : ''}" data-pulse="${t.symbol}">${price(q.price, q.currency)}</span></td><td data-l="Change"><span class="${tone(q.change)}" title="${signedMoney(q.change, 2, q.currency)}"><span class="roomy">${signedMoney(q.change, 2, q.currency)} </span>${signedPct(q.pct_change, 2)}</span></td><td data-l="Volume">${q.volume || '—'}</td><td data-l="Rel. vol.">${rvol(q)}</td><td data-l="RSI">${rsi(q.rsi)}</td><td data-l="MA20">${average(q.ma20, q.above_ma20, q.currency)}</td><td data-l="MA50">${average(q.ma50, q.above_ma50, q.currency)}</td><td data-l="Earnings">${x.days_to_earn != null && x.days_to_earn >= 0 && x.days_to_earn <= 30 ? when(x.days_to_earn) : '—'}</td><td data-l="Short">${isNum(x.short_interest) ? short(x.short_interest) : '—'}</td><td class="l ${s ? '' : 'none'}" data-l="Signal">${s ? signalBadge(s.signal, Math.round(s.confidence)) : '—'}</td><td class="acts full">${rowTools(t.symbol)}</td></tr>`;
    })}</tbody></table></div>`;
}

export async function addTicker(raw) {
  const sym = cleanSymbol(raw);
  if (!sym) return null;
  if (find(sym)) { toast(`${sym} is already on your watchlist.`); return find(sym); }
  const v = await api.get(`/api/validate/${seg(sym)}`);
  if (!v.valid) throw new Error(v.reason || v.message || `No ticker called ${sym} was found. Check the spelling.`);
  // 409 means another tab added it already
  const item = await api.post('/api/watchlist', { symbol: sym, name: v.name || '' }).catch((e) => { if (e.status === 409) return { symbol: sym, name: v.name || '', tier: 'Active Watch', tags: [] }; throw e; });
  if (!find(sym)) S.watchlist.push(item);
  S.suggestions = null;
  return { ...item, price: v.price };
}
export async function removeTicker(sym) {
  await api.del(`/api/watchlist/${seg(sym)}`);
  S.watchlist = S.watchlist.filter((t) => t.symbol !== sym);
  if (S.suggestions) S.suggestions = S.suggestions.filter((s) => s.symbol !== sym);
  delete S.quotes[sym];
}

export async function dropTicker(sym) {
  const t = find(sym), at = S.watchlist.indexOf(t);
  try { await removeTicker(sym); } catch (e) { toast(e.message, 'error'); throw e; }
  draw();
  undoToast(t, at);
}

const dialogs = (open) => rest().then(open, () => toast('That could not be loaded. Check that the app is running.', 'error'));

on('submit', {
  addTicker: (form) => busy($('button', form), 'Checking', async () => {
    try {
      const t = await addTicker(form.symbol.value);
      if (!t) return;
      form.reset();
      draw();
      startAutoRefresh();
      toast(`${t.symbol} added.`, 'ok');
      refreshQuotes({ quiet: true });
    } catch (e) { toast(e.message, 'error'); }
  }).then(() => form.symbol.focus()),
  askClaude: (form) => ask(form.q.value.trim()),
});
on('click', {
  refreshNow: () => { startAutoRefresh(); refreshQuotes(); },
  lookAll: () => { lookOpen = true; draw(); },
  dashView: async (el) => {
    if (small()) { store.set('pg_phone_view', el.dataset.key); draw(); return; }
    const was = S.preferences.density;
    S.preferences.density = el.dataset.key === 'list' ? 'expanded' : 'compact';
    draw();
    try { await api.put('/api/preferences', { density: S.preferences.density }); } catch (e) { S.preferences.density = was; draw(); toast(e.message, 'error'); }
  },
  importWatchlist: () => dialogs((d) => d.openImport('watchlist')),
  openCompare: () => dialogs((d) => d.openCompare()),
  chart: (el) => dialogs((d) => d.openChart(el.dataset.sym)),
  editTicker: (el) => dialogs((d) => d.openTicker(el.dataset.sym)),
  tag: (el) => { S.tagFilter = !el.dataset.tag || S.tagFilter === el.dataset.tag ? null : el.dataset.tag; draw(); },
  briefAgain: () => { render('#brief-body', aiWait()); loadAiBrief(true); },
  dropTicker: (el) => { el.disabled = true; dropTicker(el.dataset.sym).catch(() => { el.disabled = false; }); },
  eCompact: () => window.electronAPI.setCompactMode(),
  eFull: () => window.electronAPI.setFullMode(),
  eTop: async (el) => el.setAttribute('aria-pressed', !!await window.electronAPI.toggleAlwaysOnTop()),
});

on('change', { sortList: (el) => { store.set('pg_sort', el.value); glide(draw); } });
// Shows where each stock went when the order changes
function glide(change) {
  const all = () => new Map($$('#dashboard-content [data-card], #expanded-table tbody tr').map((c) => [c.dataset.card, c]));
  const was = new Map([...all()].map(([k, c]) => [k, c.getBoundingClientRect()]));
  change();
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  for (const [k, c] of all()) {
    const a = was.get(k), b = c.getBoundingClientRect();
    if (a && (a.x !== b.x || a.y !== b.y) && b.y < innerHeight) c.animate([{ transform: `translate(${a.x - b.x}px, ${a.y - b.y}px)` }, { transform: 'none' }], { duration: 260, easing: 'cubic-bezier(.2, .7, .2, 1)' });
  }
}

// Removing is one click, so give it a way back that keeps tags, notes and alerts
function undoToast(t, at) {
  toast(`${t.symbol} removed.`);
  const b = document.createElement('button');
  b.type = 'button';
  b.className = 'link';
  b.style.color = 'inherit';
  b.style.marginLeft = '12px';
  b.textContent = 'Undo';
  b.onclick = async () => {
    b.remove();
    try {
      await api.post('/api/watchlist', { symbol: t.symbol, name: t.name });
      await api.put(`/api/watchlist/${seg(t.symbol)}`, { tier: t.tier, notes: t.notes || '', tags: t.tags || [], alert_direction: t.alert_direction, alert_price: t.alert_price });
      S.watchlist.splice(at, 0, t);
      draw();
      refreshQuotes({ quiet: true });
    } catch (e) { toast(e.message, 'error'); }
  };
  document.getElementById('toasts').lastElementChild.append(b);
}

// The status line shows the indices on every page, so this runs whichever page is open
matchMedia('(max-width: 640px)').addEventListener('change', () => { if (S.view === 'dashboard') draw(); });
listen('quotes', () => { loadBrief(); if (S.view === 'dashboard') draw(); });
listen('first', () => { if (S.view === 'dashboard') draw(); });
listen('details', () => { if (S.view === 'dashboard') draw(); });
listen('provider', () => { if (S.view === 'dashboard') draw(); });
listen('suggestions', () => { rememberSignals(); if (S.view === 'dashboard') draw(); });
listen('watchlist', () => redraw('dashboard'));
listen('countdown', (t) => { const el = $('#countdown'); if (el) el.textContent = t ? `next in ${t}` : ''; });
listen('refreshing', (on_) => { const b = $('#refresh-now'); if (b) { b.disabled = on_; b.setAttribute('aria-busy', on_); } });
