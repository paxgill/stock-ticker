import { api, download, seg } from '../core/api.js';
import { $, html, on, render } from '../core/dom.js';
import { S, emit, listKey, listen, setSuggestions, suggestionFor, suggestionsFresh } from '../core/state.js';
import { dec, isNum, money, pct, signedNum, plural, price } from '../core/format.js';
import { term } from '../core/glossary.js';
import { aiFill } from '../core/ai.js';
import { dialog, empty, failed, icon, loading, scoreScale, signalBadge, toast } from '../core/ui.js';
import { openLogTrade } from '../dialogs/trade.js';
import { openSizing } from '../dialogs/sizing.js';
import { openTimeMachine } from '../dialogs/timemachine.js';

export function show(el) {
  render(el, html`<header class="page-head"><div><h1>Signals</h1><p>What a fixed set of rules says about each stock on your watchlist, using the <b id="signals-profile-name">${S.activeProfile?.name || 'default'}</b> profile. <button type="button" class="link no-print" data-click="openSettings" data-tab="profiles">Change profile</button></p></div>
    <div class="row no-print"><button type="button" class="btn" data-click="signalsRefresh">${icon('refresh', 16)} Refresh</button><button type="button" class="btn" data-click="signalsCsv">${icon('download', 16)} CSV</button><button type="button" class="btn" data-click="signalsPrint">${icon('print', 16)} Print or PDF</button></div></header>
    <div id="signals-content"></div>
    <p class="disclaimer">These signals come from a rule-based algorithm using your settings. They are not financial advice, and the scoreboard shows how often they have been right. Do your own research before trading.</p>`);
  if (S.suggestions) draw();
  if (!suggestionsFresh()) load(!!S.suggestions);
}

let ticket = 0;
async function load(quiet) {
  const mine = ++ticket, key = listKey();
  if (!S.watchlist.length) { render('#signals-content', empty('Nothing to analyse yet', 'Add tickers on the dashboard first.', html`<button type="button" class="btn btn-main" data-click="openView" data-view="dashboard">Go to the dashboard</button>`)); return; }
  if (!quiet) render('#signals-content', loading('Running the rules over a year of prices'));
  try {
    const r = await api.get('/api/suggestions');
    if (mine !== ticket) return;
    setSuggestions(r, key);
    emit('suggestions');
    if (S.view === 'signals') draw();
  } catch (e) { if (mine === ticket && !quiet) render('#signals-content', failed(e, 'signalsRefresh')); }
}

const mark = (d) => (d === 'bull' ? html`<span class="mark up" aria-label="Leans buy">▲</span>` : d === 'bear' ? html`<span class="mark down" aria-label="Leans sell">▼</span>` : html`<span class="mark muted" aria-label="Neutral">■</span>`);
export const reasonList = (list) => html`<ul class="reasons">${(list || []).map((r) => html`<li>${mark(r.direction)}<span><b>${r.name}.</b> ${r.reason}</span></li>`)}</ul>`;
export const regimeTag = (g) => (g?.label && g.label !== 'Undetermined' ? html`<span class="tag ${g.volatile ? 'tag-hot' : ''}" title="ADX ${g.adx ?? '—'}, ATR ${g.atr_pct ?? '—'}% (median ${g.atr_pct_median ?? '—'}%)">${g.label}</span>` : '');

function draw() {
  const list = S.suggestions;
  if (!list.length) {
    const why = S.provider?.message;
    render('#signals-content', S.watchlist.length
      ? empty('No signals came back', why || 'The price history needed for the rules could not be loaded. Yahoo may be limiting requests. Wait a few minutes and refresh.', html`<button type="button" class="btn" data-click="signalsRefresh">Try again</button>`)
      : empty('Nothing to analyse yet', 'Add tickers on the dashboard first.'));
    return;
  }
  render('#signals-content', html`<div class="articles">${list.map((s) => html`
    <article class="article" data-signal="${s.symbol}">
      <div class="article-side"><button type="button" class="sym-btn" data-click="signalDetail" data-sym="${s.symbol}">${s.symbol}</button>
        <div><span class="live">${price(s.price)}</span></div>
        <div>${signalBadge(s.signal)}</div><div class="fine">${term('score')} <b class="num">${Math.round(s.confidence)}</b></div>
        ${scoreScale(s.confidence)}<div class="slip-tags">${regimeTag(s.regime)}${s.tier ? html`<span class="tag">${s.tier}</span>` : ''}</div></div>
      <div class="article-body">${s.description ? html`<p>${s.description}</p>` : ''}${reasonList(s.signals)}
        ${s.suggested_stop ? html`<div class="stopline">${term('stop', s.suggested_stop.side === 'short' ? 'Suggested stop for a short' : undefined)} <b>${price(s.suggested_stop.price)}</b> <span class="muted">${s.suggested_stop.basis}</span></div>` : ''}
        <div class="row"><button type="button" class="btn btn-s" data-click="signalDetail" data-sym="${s.symbol}">Why this score</button>
          <button type="button" class="btn btn-s" data-click="rewind" data-sym="${s.symbol}">${icon('rewind', 15)} Rewind</button>
          <button type="button" class="btn btn-s" data-click="chart" data-sym="${s.symbol}">${icon('chart', 15)} Chart</button>
          ${s.suggested_stop ? html`<button type="button" class="btn btn-s" data-click="sizeSignal" data-sym="${s.symbol}">Size it</button>` : ''}
          <button type="button" class="btn btn-s" data-click="logSignal" data-sym="${s.symbol}">${s.signal === 'BUY' ? 'Log buy' : s.signal === 'SELL' ? 'Log sell' : 'Log trade'}</button>
          <span class="fine">Risk setting: ${s.risk_tolerance || '—'}</span></div></div></article>`)}</div>`);
}

const FAMILY = { trend: 'Trend', momentum: 'Momentum', volume_flow: 'Volume flow', oscillator: 'Oscillator' };

export async function openSignalDetail(sym) {
  let s = suggestionFor(sym);
  if (!s && !S.suggestions) { await api.get('/api/suggestions').then((r) => { setSuggestions(r, listKey()); emit('suggestions'); }).catch((e) => toast(e.message, 'error')); s = suggestionFor(sym); }
  if (!s) { dialog('signal-detail', { title: `${sym}: no breakdown`, body: html`<p>There is no analysis for this ticker right now. The rules need about a year of prices.</p>` }); return; }
  const fams = Object.entries(s.families || {});
  const top = Math.max(0.01, ...fams.map(([, f]) => Math.abs(f.contribution || 0)));
  const c = s.confirmations || {}, g = s.regime || {}, st = s.suggested_stop, sz = s.position_sizing;
  dialog('signal-detail', { title: `${sym}: why this score`, body: html`
    <div class="row">${signalBadge(s.signal)} <span>${term('score')} <b class="num">${Math.round(s.confidence)}</b> of 100</span><span class="muted">weighted sum ${signedNum(s.weighted_score, 3)}</span></div>${scoreScale(s.confidence)}
    <section class="sec"><h3>${term('regime')}</h3><p class="row">${regimeTag(g) || html`<span class="muted">Not clear</span>`} <span class="fine">${term('adx')} ${g.adx ?? '—'}, ${term('atr', 'ATR')} ${isNum(g.atr_pct) ? pct(g.atr_pct, 2) : '—'} of price (50-day median ${isNum(g.atr_pct_median) ? pct(g.atr_pct_median, 2) : '—'})${g.haircut && g.haircut !== 1 ? `, score pulled toward neutral ×${g.haircut}` : ''}</span></p></section>
    <section class="sec"><h3>What each ${term('family')} added</h3><div class="fam">${fams.length ? fams.map(([k, f]) => { const v = f.contribution || 0; return html`<div>${FAMILY[k] || k}<small>${signedNum(f.score, 2)} × ${dec(f.eff_weight, 2)}</small></div><div class="fam-track"><i class="${v >= 0 ? 'up' : 'down'}" style="width:${(Math.abs(v) / top) * 50}%"></i></div><div class="num">${signedNum(v, 3)}</div>`; }) : html`<p class="muted">No data.</p>`}</div></section>
    <section class="sec"><h3>Confirmation rules</h3><ul class="bul"><li>${plural(c.families_agreeing ?? 0, 'family agrees', 'families agree')}, and ${c.required ?? 2} are needed${c.agreeing_families?.length ? `: ${c.agreeing_families.join(', ')}` : ''}.</li>
      ${c.regime_gate_applied ? html`<li>The signal went against the main trend, so it was held back to Hold.</li>` : ''}${c.capped_to_hold && !c.regime_gate_applied ? html`<li>Not enough families agreed, so it was held back to Hold.</li>` : ''}${(c.notes || []).map((n) => html`<li>${n}</li>`)}</ul></section>
    ${st ? html`<section class="sec"><h3>${term('stop')} and size</h3><dl class="stats"><div><dt>Price now</dt><dd>${price(s.price)}</dd></div><div><dt>${st.side === 'short' ? 'Short stop' : 'Stop'}</dt><dd>${price(st.price)}</dd></div><div><dt>Distance</dt><dd>${money(st.distance)}<small>${pct(st.pct)}, ${dec(st.atr_multiple, 1)} × ATR of ${money(st.atr)}</small></dd></div></dl>
      ${sz?.position_pct ? html`<p class="fine" style="margin-top:10px">${sz.note}</p>` : ''}<p style="margin-top:12px"><button type="button" class="btn" data-click="sizeSignal" data-sym="${sym}">Work out a position size</button></p></section>` : ''}
    <section class="sec" id="sd-ai"></section><p class="disclaimer">${s.disclaimer || 'Algorithmic output, not financial advice. Do your own research before trading.'}</p>` });
  aiSymbol = sym;
  explain(false);
}
let aiSymbol = null;
const explain = (force) => aiFill('sd-ai', () => api.get(`/api/ai/signal-explanation/${seg(aiSymbol)}${force ? '?force=1' : ''}`), 'signalAgain');

on('click', {
  signalsRefresh: () => load(false),
  signalsCsv: () => download('/api/suggestions/export/csv', 'suggestions.csv').catch((e) => toast(e.message, 'error')),
  signalsPrint: () => window.print(),
  signalDetail: (el) => openSignalDetail(el.dataset.sym),
  signalAgain: () => explain(true),
  rewind: (el) => openTimeMachine(el.dataset.sym),
  sizeSignal: (el) => { const s = suggestionFor(el.dataset.sym); openSizing({ symbol: s.symbol, entry: s.price, stop: s.suggested_stop?.price }); },
  logSignal: (el) => {
    const s = suggestionFor(el.dataset.sym);
    openLogTrade({ symbol: s.symbol, action: s.signal === 'SELL' ? 'Sell' : 'Buy', price: S.quotes[s.symbol]?.price ?? s.price, signal: s.signal, confidence: s.confidence, notes: `${s.signal} signal, score ${Math.round(s.confidence)}` });
  },
});
listen('profile', () => { ticket++; S.suggestions = null; if (S.view === 'signals') show($('#view-signals')); });
