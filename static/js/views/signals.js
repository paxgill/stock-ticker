import { api, download, seg } from '../core/api.js';
import { $, html, on, render } from '../core/dom.js';
import { S, emit, listKey, listen, setSuggestions, suggestionFor, suggestionsFresh } from '../core/state.js';
import { count, dec, isNum, pct, signedNum, signedPct, plural, price } from '../core/format.js';
import { term } from '../core/glossary.js';
import { aiFill } from '../core/ai.js';
import { small } from '../core/charts.js';
import { dialog, empty, failed, icon, loading, scoreScale, segmented, signalBadge, toast } from '../core/ui.js';
import { openLogTrade } from '../dialogs/trade.js';
import { openSizing } from '../dialogs/sizing.js';
import { openTimeMachine } from '../dialogs/timemachine.js';

// What the test says about the settings in use. The defaults are the first preset.
function tested() {
  const p = S.activeProfile, t = p ? p.tested : S.strategyPresets[0]?.tested;
  return html`A score describes the chart. It does not tell you what comes next. ${!p ? 'You are using the default settings. ' : t ? `Your settings are the ${t.preset} preset. ` : ''}${t ? `${t.text} No preset was reliably better than another.` : p ? 'Your own settings have not been tested. The presets were, and none had a measurable edge over the next 20 days.' : 'In a test on 435 US stocks none of the presets had a measurable edge over the next 20 days.'}`;
}
export function show(el) {
  render(el, html`<header class="page-head"><div><h1>Signals</h1><p>What a fixed set of rules says about each stock on your watchlist, using the <b id="signals-profile-name">${S.activeProfile?.name || 'default'}</b> profile. <button type="button" class="link no-print" data-click="openSettings" data-tab="profiles">Change profile</button></p></div>
    <div class="row no-print"><button type="button" class="btn" data-click="signalsRefresh">${icon('refresh', 16)} Refresh</button><button type="button" class="btn" data-click="signalsCsv">${icon('download', 16)} CSV</button><button type="button" class="btn" data-click="signalsPrint">${icon('print', 16)} Print or PDF</button></div></header>
    <p class="notice" id="signals-tested">${tested()}</p>
    <details class="more" data-toggle-evidence style="margin:12px 0 24px"><summary>What happened after past scores</summary><div id="signals-evidence" style="margin-top:12px"></div></details>
    <div id="signals-content"></div>
    <p class="disclaimer">These signals come from a rule-based algorithm using your settings. They are not financial advice, and the scoreboard shows how often they have been right. Do your own research before trading.</p>`);
  $('[data-toggle-evidence]').addEventListener('toggle', evidence, { once: true });
  if (S.suggestions) draw();
  if (!suggestionsFresh()) load(!!S.suggestions);
}

async function evidence() {
  render('#signals-evidence', loading('Getting the test results', 1));
  try {
    const e = await api.get('/api/evidence');
    if (!$('#signals-evidence')) return;
    const mine = S.activeProfile, other = mine && mine.tested?.preset !== 'Classic Balanced';
    render('#signals-evidence', html`${other ? html`<p><b>This table is for the default settings, not for ${mine.name}.</b></p>` : ''}<p>${e.summary}</p><div class="scroll-x"><table class="tbl" style="margin-top:12px"><thead><tr><th scope="col" class="l">Score</th><th scope="col">Went up</th><th scope="col">Plausible range</th><th scope="col">Against all stocks</th><th scope="col">Plausible range</th><th scope="col">Stock-days</th></tr></thead>
      <tbody>${e.scores.map((b) => html`<tr><td class="l">${b.from} to ${b.to}</td><td>${pct(b.up, 0)}</td><td>${pct(b.up_low, 0)} to ${pct(b.up_high, 0)}</td><td>${signedPct(b.edge)}</td><td>${signedPct(b.edge_low)} to ${signedPct(b.edge_high)}</td><td>${count(b.n)}</td></tr>`)}</tbody></table></div>
      <p class="fine" style="margin-top:8px">${e.days} trading days after each score, default settings, before costs. Any stock on any day went up ${pct(e.went_up, 0)} of the time. ${e.caution}</p>`);
  } catch (e) { if ($('#signals-evidence')) render('#signals-evidence', failed(e)); }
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

// What the rules see, as a count. Not a forecast, so it doesn't start with Buy or Sell.
function lean(s) {
  const n = (d) => (s.signals || []).filter((x) => x.direction === d).length, up = n('bull'), down = n('bear'), all = (s.signals || []).length;
  return html`${up} of ${all} clues on this chart lean up, ${down} ${down === 1 ? 'leans' : 'lean'} down${all - up - down ? ` and ${all - up - down} ${all - up - down === 1 ? 'is' : 'are'} neutral` : ''}.`;
}
const record = (p) => (p ? html`<p class="record">Stocks with a score in the ${p.from}s were higher ${p.days} trading days later ${pct(p.up, 0)} of the time. For any stock on any day it was ${pct(p.went_up, 0)}.</p>` : '');
let only = null;

function draw() {
  const list = S.suggestions;
  if (!list.length) {
    const why = S.provider?.message;
    render('#signals-content', S.watchlist.length
      ? empty('No signals came back', why || 'The price history needed for the rules could not be loaded. Yahoo may be limiting requests. Wait a few minutes and refresh.', html`<button type="button" class="btn" data-click="signalsRefresh">Try again</button>`)
      : empty('Nothing to analyse yet', 'Add tickers on the dashboard first.'));
    return;
  }
  const has = (k) => list.filter((s) => s.signal === k).length;
  if (only && !has(only)) only = null;
  const open = !small();
  render('#signals-content', html`${list.length > 1 ? html`<div class="picker no-print">${segmented('signalOnly', [['', `All ${list.length}`], ...[['BUY', 'Buy'], ['HOLD', 'Hold'], ['SELL', 'Sell']].filter(([k]) => has(k)).map(([k, n]) => [k, `${n} ${has(k)}`])], only || '', 'Show')}</div>` : ''}<div class="articles">${list.filter((s) => !only || s.signal === only).map((s) => html`
    <article class="article" data-signal="${s.symbol}">
      <div class="article-side"><button type="button" class="sym-btn" data-click="signalDetail" data-sym="${s.symbol}">${s.symbol}</button>
        <div><span class="live">${price(s.price, s.currency)}</span></div>
        <div><span class="fine">Rules say</span> ${signalBadge(s.signal)}</div><div class="fine">${term('score')} <b class="num">${Math.round(s.confidence)}</b></div>
        ${scoreScale(s.confidence)}<div class="slip-tags">${regimeTag(s.regime)}${s.tier ? html`<span class="tag">${s.tier}</span>` : ''}</div></div>
      <div class="article-body"><p>${lean(s)}</p>${record(s.past)}
        <details class="more" ${open ? 'open' : ''}><summary>The ${plural((s.signals || []).length, 'clue')}</summary>${s.description ? html`<p class="reading">${s.description}</p>` : ''}${reasonList(s.signals)}</details>
        ${s.suggested_stop ? html`<div class="stopline">${term('stop', s.suggested_stop.side === 'short' ? 'Suggested stop for a short' : undefined)} <b>${price(s.suggested_stop.price, s.currency)}</b> <span class="muted">${s.suggested_stop.basis}</span></div>` : ''}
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
    ${s.past ? html`<p class="fine">After past scores from ${s.past.from} to ${s.past.to}, stocks were higher ${s.past.days} trading days later ${pct(s.past.up, 0)} of the time (plausibly ${pct(s.past.up_low, 0)} to ${pct(s.past.up_high, 0)}). For any stock on any day it was ${pct(s.past.went_up, 0)}. So the score itself added nothing we could measure.</p>` : ''}
    <section class="sec"><h3>${term('regime')}</h3><p class="row">${regimeTag(g) || html`<span class="muted">Not clear</span>`} <span class="fine">${term('adx')} ${g.adx ?? '—'}, ${term('atr', 'ATR')} ${isNum(g.atr_pct) ? pct(g.atr_pct, 2) : '—'} of price (50-day median ${isNum(g.atr_pct_median) ? pct(g.atr_pct_median, 2) : '—'})${g.haircut && g.haircut !== 1 ? `, score pulled toward neutral ×${g.haircut}` : ''}</span></p></section>
    <section class="sec"><h3>What each ${term('family')} added</h3><div class="fam">${fams.length ? fams.map(([k, f]) => { const v = f.contribution || 0; return html`<div>${FAMILY[k] || k}<small>${signedNum(f.score, 2)} × ${dec(f.eff_weight, 2)}</small></div><div class="fam-track"><i class="${v >= 0 ? 'up' : 'down'}" style="width:${(Math.abs(v) / top) * 50}%"></i></div><div class="num">${signedNum(v, 3)}</div>`; }) : html`<p class="muted">No data.</p>`}</div></section>
    <section class="sec"><h3>Confirmation rules</h3><ul class="bul"><li>${plural(c.families_agreeing ?? 0, 'family agrees', 'families agree')}, and ${c.required ?? 2} are needed${c.agreeing_families?.length ? `: ${c.agreeing_families.join(', ')}` : ''}.</li>
      ${c.regime_gate_applied ? html`<li>The signal went against the main trend, so it was held back to Hold.</li>` : ''}${c.capped_to_hold && !c.regime_gate_applied ? html`<li>Not enough families agreed, so it was held back to Hold.</li>` : ''}${(c.notes || []).map((n) => html`<li>${n}</li>`)}</ul></section>
    ${st ? html`<section class="sec"><h3>${term('stop')} and size</h3><dl class="stats"><div><dt>Price now</dt><dd>${price(s.price, s.currency)}</dd></div><div><dt>${st.side === 'short' ? 'Short stop' : 'Stop'}</dt><dd>${price(st.price, s.currency)}</dd></div><div><dt>Distance</dt><dd>${price(st.distance, s.currency)}<small>${pct(st.pct)}, ${dec(st.atr_multiple, 1)} × ATR of ${price(st.atr, s.currency)}</small></dd></div></dl>
      ${sz?.position_pct ? html`<p class="fine" style="margin-top:10px">${sz.note}</p>` : ''}<p style="margin-top:12px"><button type="button" class="btn" data-click="sizeSignal" data-sym="${sym}">Work out a position size</button></p></section>` : ''}
    <section class="sec" id="sd-ai"></section><p class="disclaimer">${s.disclaimer || 'Algorithmic output, not financial advice. Do your own research before trading.'}</p>` });
  aiSymbol = sym;
  explain(false);
}
let aiSymbol = null;
const explain = (force) => aiFill('sd-ai', () => api.get(`/api/ai/signal-explanation/${seg(aiSymbol)}${force ? '?force=1' : ''}`), 'signalAgain');

on('click', {
  signalOnly: (el) => { only = el.dataset.key || null; draw(); },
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
