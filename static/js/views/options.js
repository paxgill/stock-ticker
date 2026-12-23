// Options ideas: score the watchlist against a strategy and show what each trade could do
import { api, seg } from '../core/api.js';
import { $, html, on, render } from '../core/dom.js';
import { S, cleanSymbol, listKey } from '../core/state.js';
import { count, dec, isNum, longDate, money, pct, signedMoney } from '../core/format.js';
import { term } from '../core/glossary.js';
import { dialog, closeDialog, empty, failed, icon, loading, notice, riskTag } from '../core/ui.js';
import { OPTIONS_STRATEGIES } from '../data/options_strategies.js';
import { OPT_QUIZ_QUESTIONS, matchList, rankOptions, runQuiz } from '../dialogs/quiz.js';
import { ivNeed } from '../dialogs/optionspanel.js';

const st = { list: '', id: null, over: {}, extra: [], results: null, ticket: 0, ranked: null, open: false };
const strat = () => OPTIONS_STRATEGIES.find((s) => s.id === st.id);

export function show(el) {
  if (st.results && st.list !== listKey()) st.results = null;
  else if (el.firstChild && el.dataset.id === String(st.id) && !st.ranked) return;
  el.dataset.id = st.id;
  if (st.id) results(el); else landing(el);
}
function landing(el) {
  render(el, html`<header class="page-head"><div><h1>Options ideas</h1><p>Pick a strategy and see how it fits each stock on your watchlist, with what you could gain and lose in dollars.</p></div><div class="row"><button type="button" class="btn btn-main" data-click="osQuiz">${st.ranked ? 'Take the quiz again' : 'Help me choose'}</button>${st.ranked ? html`<button type="button" class="btn" data-click="osStartOver">Show all strategies</button>` : ''}</div></header>
    ${notice('Options can lose all their value, and some strategies can lose more than you put in. Prices are halfway between the last bid and ask, or a model estimate (Black-Scholes) when there is no quote. Check with your broker before trading.', 'warn')}
    ${st.ranked ? html`<section id="optsig-matches"><h2>Closest to your answers</h2>${matchList(st.ranked, (r) => html`<button type="button" class="btn ${r === st.ranked[0] ? 'btn-main' : ''}" data-click="osPick" data-id="${r.id}">Check my watchlist</button>`)}</section>`
      : html`<h2 style="margin:26px 0 12px">All ${OPTIONS_STRATEGIES.length} strategies</h2><div class="strats" id="optsig-strategies">${OPTIONS_STRATEGIES.map((s) => html`<button type="button" class="strat" data-click="osPick" data-id="${s.id}"><b>${s.name}</b><span>${s.type}, ${s.legs} ${s.legs === 1 ? 'leg' : 'legs'}</span><span class="${s.risk_type === 'defined' ? '' : 'hot'}">${s.risk_type === 'defined' ? 'Loss is capped' : /unlimited/i.test(s.max_loss) ? 'No limit on losses' : 'Loss can be very large'}</span></button>`)}</div>`}`);
}
const def = (s) => { const t = s.trend_requirement || 'any'; return { ivr_min: s.ivr_min ?? 0, ivr_max: s.ivr_max ?? 100, dte: s.dte_entry || 45, take_profit: s.profit_target_pct || 50, rsi_signal: s.rsi_signal || 'any', iv_regime: s.iv_regime || 'any', trend_requirement: t.includes('200') ? (t.includes('above') ? 'bullish' : 'bearish') : t }; };
const val = (k) => st.over[k] ?? def(strat())[k];
function results(el) {
  const s = strat();
  const pick = (k, label, opts, t) => html`<div class="field"><label for="os-${k}">${t ? term(t, label) : label}</label><select id="os-${k}" data-change="osParam" data-k="${k}">${opts.map(([v, n]) => html`<option value="${v}" ${String(val(k)) === v ? 'selected' : ''}>${n}</option>`)}</select></div>`;
  const slide = (k, label) => html`<div class="field"><label for="os-${k}">${label} <output id="os-${k}-v" class="num">${val(k)}</output></label><input id="os-${k}" type="range" min="0" max="100" value="${val(k)}" data-input="osParam" data-k="${k}"></div>`;
  render(el, html`<header class="page-head"><div><h1>${s.name}</h1><p>${s.description}</p><p class="row" style="margin-top:10px"><span class="tag">${s.type}</span>${riskTag(s)}<span class="tag">${s.legs} ${s.legs === 1 ? 'leg' : 'legs'}</span><span class="tag">${ivNeed(s)}</span></p></div><div class="row"><button type="button" class="btn" data-click="osReset">Change strategy</button><button type="button" class="btn" data-click="osScan">${icon('refresh', 16)} Rescan</button></div></header>
    <details class="more" id="os-params" ${st.open ? 'open' : ''} style="margin-bottom:20px"><summary>Change what counts as a match</summary><form data-submit="osScan" style="margin-top:16px"><div class="controls">
      ${slide('ivr_min', html`Lowest ${term('ivr')}`)}${slide('ivr_max', html`Highest ${term('ivr')}`)}
      <div class="field"><label for="os-dte">${term('dte')}</label><input id="os-dte" type="number" min="7" max="730" value="${val('dte')}" data-input="osParam" data-k="dte"></div><div class="field"><label for="os-take_profit">Take profit at, % of the most</label><input id="os-take_profit" type="number" min="10" max="100" value="${val('take_profit')}" data-input="osParam" data-k="take_profit"></div>
      ${pick('rsi_signal', 'RSI', [['any', 'Any'], ['neutral', 'Neutral, 30 to 70'], ['oversold', 'Low, under 35'], ['overbought', 'High, over 65']], 'rsi')}${pick('iv_regime', 'Options are', [['any', 'Cheap or expensive'], ['high', 'Expensive (high IV)'], ['low', 'Cheap (low IV)']], 'iv')}${pick('trend_requirement', 'Stock is', [['any', 'Doing anything'], ['bullish', 'Trending up'], ['bearish', 'Trending down'], ['consolidating', 'Moving sideways']])}
      <div class="field wide"><label for="os-extra">Also check these tickers</label><input id="os-extra" class="sym-in" placeholder="QQQ, IWM" autocomplete="off" value="${st.extra.join(', ')}"></div><button class="btn btn-main">Apply and rescan</button></div></form></details><div id="optsig-cards" aria-live="polite"></div>`);
  $('#os-params').addEventListener('toggle', (e) => { st.open = e.target.open; });
  if (st.results) draw(); else scan();
}
async function scan() {
  const mine = ++st.ticket;
  st.list = listKey();
  if ($('#os-extra')) st.extra = [...new Set($('#os-extra').value.split(/[\s,;]+/).map(cleanSymbol).filter(Boolean))].slice(0, 20);
  if (!S.watchlist.length && !st.extra.length) { render('#optsig-cards', empty('Nothing to check', 'Add tickers to your watchlist, or type some under “Change what counts as a match”.')); return; }
  render('#optsig-cards', loading('Checking each ticker. This can take half a minute.'));
  const q = new URLSearchParams();
  const o = st.over;
  for (const k of ['ivr_min', 'ivr_max', 'rsi_signal', 'iv_regime', 'trend_requirement', 'take_profit']) if (o[k] != null) q.set(k, o[k]);
  if (o.dte) { const w = Math.max(5, Math.round(o.dte * 0.25)); q.set('dte_min', Math.max(1, o.dte - w)); q.set('dte_max', o.dte + w); }
  let url;
  // The scan route adds tickers to the watchlist, the recommend route replaces it
  if (st.extra.length) { q.set('strategy_id', st.id); q.set('top_n', 25); q.set('tickers', st.extra.join()); url = `/api/options/signals/scan?${q}`; } else url = `/api/options/signals/recommend/${seg(st.id)}${[...q].length ? `?${q}` : ''}`;
  try { const r = await api.get(url, { timeout: 180000 }); if (mine !== st.ticket) return; st.results = Array.isArray(r) ? r : r.results || []; if ($('#optsig-cards')) draw(); } catch (e) { if (mine === st.ticket && $('#optsig-cards')) render('#optsig-cards', failed(e, 'osScan')); }
}
// The plan text comes with dates like 2027-01-22. Write them out, and keep each on one line.
const plain = (text) => String(text ?? '').replace(/\b\d{4}-\d{2}-\d{2}\b/g, (d) => longDate(d).replace(/ /g, '\u00a0'));
const FIT = { OPEN: 'Good fit', MONITOR: 'Partial fit', AVOID: 'Poor fit' };
function draw() {
  const r = st.results;
  if (!r.length) { render('#optsig-cards', empty('Nothing came back', S.provider?.message || 'None of these tickers has option prices right now. Yahoo may be limiting requests, or the market data may be missing.', html`<button type="button" class="btn" data-click="osScan">Try again</button>`)); return; }
  const n = (k) => r.filter((x) => x.signal === k).length;
  render('#optsig-cards', html`<p class="verdict">${n('OPEN')} of ${r.length} fit this strategy well right now${n('MONITOR') ? `, ${n('MONITOR')} partly` : ''}.</p><p class="fine">The fit says how well conditions match the strategy’s own rules. It is not the chance of making money.</p>${r.every((x) => x.current_iv == null) ? notice('No option prices came back, so these fits only go by trend and RSI. Yahoo may be limiting requests. Rescan in a few minutes.', 'warn') : ''}${r.filter((x) => x.signal !== 'AVOID').map(card)}${n('AVOID') ? html`<details class="more" id="os-poor" ${n('AVOID') === r.length ? 'open' : ''} style="margin-top:22px"><summary>Poor fits (${n('AVOID')})</summary>${r.map((x, i) => (x.signal === 'AVOID' ? card(x, `a${i}`) : ''))}</details>` : ''}<p class="disclaimer">Prices are estimates from Black-Scholes with Yahoo’s implied volatility. Not real quotes and not financial advice.</p>`);
}
function card(r, i) {
  const t = r.suggested_trade, p = r.plain_english_plan;
  const loss = t && (t.max_loss_unlimited || (t.max_loss == null && !t.payoff_note) ? 'No limit' : t.max_loss == null ? 'Depends' : money(Math.abs(t.max_loss), 0));
  const gain = t && (t.max_gain_unlimited || (t.max_gain == null && !t.payoff_note) ? 'No limit' : t.max_gain == null ? 'Depends' : money(t.max_gain, 0));
  return html`<article class="idea" data-idea="${r.ticker}"><header><h3><button type="button" class="sym-btn" style="font-size:inherit" data-click="chart" data-sym="${r.ticker}">${r.ticker}</button></h3><span class="fit fit-${r.signal}">${FIT[r.signal] || r.signal}</span><span class="num">${count(r.confidence)}% match</span><span class="fine">${term('iv')} <b class="num">${pct(r.current_iv)}</b></span><span class="fine">${term('ivr')} <b class="num">${dec(r.ivr, 0)}</b></span><span class="fine">${term('rsi')} <b class="num">${dec(r.rsi, 0)}</b></span><span class="fine">Recent trend <b>${{ bullish: 'up', bearish: 'down', consolidating: 'sideways' }[r.trend] || r.trend}</b></span></header>
    <div>${r.earnings_risk ? notice(html`<b>Earnings on ${longDate(r.earnings_date)}</b>, before this expires. Options often get cheaper right after a report even if you guess the direction right (${term('ivcrush')}). Consider a later date, or wait.`, 'warn') : ''}
      ${p ? html`<p class="idea-sum">${plain(p.summary)}</p><dl class="plan"><dt>Order, about</dt><dd>${(p.order_lines || []).map((l) => html`<code>${l.replace(' (estimate)', '')}</code>`)}</dd><dt>Can gain</dt><dd>${plain(p.max_gain_note)}</dd><dt>Can lose</dt><dd>${plain(p.max_loss_note)}</dd><dt>${term('breakeven')}</dt><dd>${plain(p.breakeven)}</dd><dt>Exit</dt><dd>${plain(p.exit_plan)}</dd></dl>` : html`<p class="muted">${r.trade_note || 'No trade could be built for this ticker.'}</p>`}
      ${r.reasons?.length ? html`<details class="more" style="margin-top:12px"><summary>Why this score</summary><ul class="bul" style="margin-top:6px">${r.reasons.map((x) => html`<li>${x}</li>`)}</ul></details>` : ''}</div>
    ${t ? html`<div>${payoff(t, r, i)}<dl class="stats"><div><dt>${t.credit_debit >= 0 ? 'You collect' : 'You pay'}</dt><dd>${money(Math.abs(t.credit_debit ?? NaN), 0)}</dd></div><div><dt>Most to gain</dt><dd>${gain}</dd></div><div><dt>Most to lose</dt><dd>${loss}</dd></div><div><dt>Take profit at</dt><dd>${pct(t.profit_target_pct, 0)}<small class="muted">${t.credit_debit >= 0 ? 'of the most it can make' : 'of what you paid'}</small></dd></div></dl>
      <details class="more" style="margin-top:12px"><summary>${t.long_expiry && t.long_expiry !== t.expiry ? `Contracts, expiring ${longDate(t.expiry)} and ${longDate(t.long_expiry)}` : `Contracts, expiring ${longDate(t.expiry)} (${t.dte} days)`}</summary><table class="tbl" style="margin-top:8px"><thead><tr><th scope="col">Side</th><th scope="col" class="l">Type</th><th scope="col">${term('strike')}</th><th scope="col">Qty</th><th scope="col">About</th></tr></thead><tbody>${(t.legs || []).map((l) => html`<tr><td class="l"><b>${l.action === 'SELL' ? 'Sell' : l.action === 'BUY' ? 'Buy' : l.action}</b></td><td class="l">${String(l.type).toLowerCase()}${l.expiry && t.long_expiry !== t.expiry ? html`<small>${longDate(l.expiry)}</small>` : ''}</td><td>${isNum(l.strike) ? money(l.strike) : l.strike ?? '—'}</td><td>${l.qty}</td><td>${isNum(l.price) ? money(l.price) : l.price ?? '—'}</td></tr>`)}</tbody></table>${t.pricing_note ? html`<p class="fine" style="margin-top:6px">${t.pricing_note}</p>` : ''}</details></div>` : ''}</article>`;
}

// Profit at expiry against stock price, with a slider to read any point
const G = { w: 520, h: 210, l: 58, r: 12, t: 14, b: 26 };
const geo = new Map();
function payoff(t, r, i) {
  const xs = t.payoff?.prices || [], ys = t.payoff?.pnl || [];
  if (xs.length < 2) return html`<p class="muted">No payoff chart for this one.</p>`;
  const x0 = xs[0], x1 = xs.at(-1), lo0 = Math.min(0, ...ys), hi0 = Math.max(0, ...ys), padY = (hi0 - lo0 || 1) * 0.08, lo = lo0 - padY, hi = hi0 + padY;
  const X = (v) => G.l + ((v - x0) / (x1 - x0)) * (G.w - G.l - G.r), Y = (v) => G.t + ((hi - v) / (hi - lo)) * (G.h - G.t - G.b), f = (v) => v.toFixed(1);
  const line = xs.map((v, k) => `${k ? 'L' : 'M'}${f(X(v))},${f(Y(ys[k]))}`).join(''), zero = Y(0), area = `${line}L${f(X(x1))},${f(zero)}L${f(X(x0))},${f(zero)}Z`, id = `po-${i}`;
  geo.set(id, { xs, ys, X, Y, t: r.ticker });
  const spot = Math.max(x0, Math.min(x1, r.spot)), near = xs.reduce((b, v, k) => (Math.abs(v - spot) < Math.abs(xs[b] - spot) ? k : b), 0);
  const be = (t.breakevens || []).filter((b) => b >= x0 && b <= x1), step = (x1 - x0) / 4;
  return html`<div class="payoff" id="${id}"><h4 class="lbl">Profit at expiry</h4><svg viewBox="0 0 ${G.w} ${G.h}" role="img" aria-label="Payoff chart. ${be.length ? `Breaks even at ${be.map((b) => money(b)).join(' and ')}.` : 'No break-even in this range.'}">
      <clipPath id="${id}-a"><rect x="0" y="0" width="${G.w}" height="${f(zero)}"/></clipPath><clipPath id="${id}-b"><rect x="0" y="${f(zero)}" width="${G.w}" height="${G.h}"/></clipPath>
      <path class="po-gain" clip-path="url(#${id}-a)" d="${area}"/><path class="po-loss" clip-path="url(#${id}-b)" d="${area}"/><line class="po-zero" x1="${G.l}" x2="${G.w - G.r}" y1="${f(zero)}" y2="${f(zero)}"/>
      <line class="po-spot" x1="${f(X(spot))}" x2="${f(X(spot))}" y1="${G.t}" y2="${G.h - G.b}"/><path class="po-line" d="${line}"/>
      ${be.map((b) => html`<circle class="po-be" cx="${f(X(b))}" cy="${f(zero)}" r="4.5"/>`)}
      <text x="${G.l - 8}" y="${f(Y(hi0) + 4)}" text-anchor="end">${hi0 > 0 ? signedMoney(hi0, 0) : '$0'}</text>${lo0 < 0 && Y(lo0) - Y(hi0) > 16 ? html`<text x="${G.l - 8}" y="${f(Y(lo0) + 4)}" text-anchor="end">${signedMoney(lo0, 0)}</text>` : ''}${hi0 > 0 && lo0 < 0 && zero - Y(hi0) > 16 && Y(lo0) - zero > 16 ? html`<text x="${G.l - 8}" y="${f(zero + 4)}" text-anchor="end">$0</text>` : ''}
      ${[0, 1, 2, 3, 4].map((k) => html`<text x="${f(X(x0 + step * k))}" y="${G.h - 6}" text-anchor="${k === 0 ? 'start' : k === 4 ? 'end' : 'middle'}">${money(x0 + step * k, x1 < 20 ? 1 : 0)}</text>`)}
      <line class="po-cur" x1="${f(X(xs[near]))}" x2="${f(X(xs[near]))}" y1="${G.t}" y2="${G.h - G.b}"/><circle class="po-dot" cx="${f(X(xs[near]))}" cy="${f(Y(ys[near]))}" r="5"/></svg>
    <label class="sr" for="${id}-r">${r.ticker} price at expiry</label><input type="range" id="${id}-r" min="0" max="${xs.length - 1}" value="${near}" data-input="payoff" data-po="${id}" style="margin-left:${(G.l / G.w) * 100 - 1.5}%;width:${((G.w - G.l - G.r) / G.w) * 100 + 3}%">
    <p class="payoff-read" id="${id}-t">${readout(r.ticker, xs[near], ys[near])}</p><p class="fine">Dashed line: price now, ${money(r.spot)}. ${be.length ? html`Circles: ${term('breakeven')} at ${be.map((b) => money(b)).join(' and ')}.` : ''} ${t.payoff_note || ''}</p></div>`;
}
const readout = (sym, x, y) => html`If ${sym} ends at <b>${money(x)}</b> you ${y >= 0 ? 'make' : 'lose'} <b class="${y >= 0 ? 'up' : 'down'}">${money(Math.abs(y), 0)}</b>.`;

on('input', {
  payoff: (el) => { const id = el.dataset.po, g = geo.get(id), k = Number(el.value), box = $(`#${id}`), x = g.X(g.xs[k]).toFixed(1), c = $('.po-cur', box), d = $('.po-dot', box); c.setAttribute('x1', x); c.setAttribute('x2', x); d.setAttribute('cx', x); d.setAttribute('cy', g.Y(g.ys[k]).toFixed(1)); render(`#${id}-t`, readout(g.t, g.xs[k], g.ys[k])); el.setAttribute('aria-valuetext', $(`#${id}-t`).textContent); },
  osParam: (el) => param(el),
});
function param(el) {
  const k = el.dataset.k;
  if (el.type === 'number') { if (el.checkValidity() && el.value !== '') st.over[k] = Number(el.value); } else st.over[k] = el.type === 'range' ? Number(el.value) : el.value;
  // Keep lowest at or below highest
  if (k === 'ivr_min' && st.over.ivr_min > val('ivr_max')) set('ivr_max', st.over.ivr_min);
  if (k === 'ivr_max' && st.over.ivr_max < val('ivr_min')) set('ivr_min', st.over.ivr_max);
  const o = $(`#os-${k}-v`); if (o) o.textContent = el.value;
}
const set = (k, v) => { st.over[k] = v; $(`#os-${k}`).value = v; $(`#os-${k}-v`).textContent = v; };
on('change', { osParam: (el) => param(el) });
on('submit', { osScan: () => scan() });
on('click', {
  osScan: () => scan(),
  osPick: (el) => { Object.assign(st, { id: el.dataset.id, over: {}, results: null, ranked: null }); show($('#view-optsig')); window.scrollTo(0, 0); $('#main').focus({ preventScroll: true }); },
  osReset: () => { Object.assign(st, { id: null, over: {}, results: null, extra: [], ranked: null }); st.ticket++; show($('#view-optsig')); window.scrollTo(0, 0); },
  osStartOver: () => { st.ranked = null; landing($('#view-optsig')); },
  osQuiz: () => { dialog('optsig-quiz', { title: 'Find an options strategy', size: 'dlg-full', body: html`<div id="os-quiz-host"></div>` }); runQuiz($('#os-quiz-host'), OPT_QUIZ_QUESTIONS, (a) => { st.ranked = rankOptions(a).slice(0, 5); closeDialog('optsig-quiz'); landing($('#view-optsig')); $('#optsig-matches .btn')?.focus({ preventScroll: true }); }); },
});
