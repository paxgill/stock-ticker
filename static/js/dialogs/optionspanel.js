// Options inside the chart dialog: chain, strategy guide, questionnaire
import { api, seg } from '../core/api.js';
import { $, $$, html, on, render } from '../core/dom.js';
import { compact, count, dec, isNum, longDate, money, pct } from '../core/format.js';
import { term } from '../core/glossary.js';
import { plot, small } from '../core/charts.js';
import { failed, loading, press, riskTag, segmented } from '../core/ui.js';
import { OPTIONS_STRATEGIES } from '../data/options_strategies.js';
import { OPT_QUIZ_QUESTIONS, matchList, rankOptions, runQuiz } from './quiz.js';

let sym = null, sub = 'chain', side = 'calls', sort = ['strike', 'asc'], chain = null, expiry = null, ticket = 0, filter = 'All';
const cache = new Map();

export function mountOptions(el, symbol) {
  if (sym !== symbol) { chain = null; expiry = null; }
  sym = symbol;
  render(el, html`${segmented('optSub', [['chain', 'Prices'], ['guide', 'Strategy guide'], ['quiz', 'Find a strategy']], sub, 'Options section')}<div id="opt-body" style="margin-top:18px"></div>`);
  go(sub);
}
// A new ticket, so prices still on their way cannot land on top of another tab
function go(k) { sub = k; ticket++; ({ chain: chainPane, guide: () => guide(), quiz })[k](); }

async function chainPane() {
  const mine = ++ticket, at = sym;
  render('#opt-body', loading('Getting the option prices'));
  const [ex, sum] = await Promise.all([api.get(`/api/options/expirations/${seg(at)}`).catch((e) => e), api.get(`/api/options/summary/${seg(at)}`).catch(() => null)]);
  if (mine !== ticket || !$('#opt-body')) return;
  if (ex instanceof Error) { render('#opt-body', failed(ex, 'optRetry')); return; }
  const list = ex.expirations || [];
  if (!list.length) { render('#opt-body', html`<p class="muted">No options are listed for ${at}.</p>`); return; }
  if (!list.includes(expiry)) expiry = list[0];
  const s = sum && !sum.error ? sum : {};
  render('#opt-body', html`<dl class="stats"><div><dt>${term('pcr')}</dt><dd>${dec(s.put_call_ratio)}</dd></div><div><dt>${term('maxpain')}</dt><dd>${money(s.max_pain)}</dd></div><div><dt>Open calls</dt><dd>${compact(s.total_call_oi)}</dd></div><div><dt>Open puts</dt><dd>${compact(s.total_put_oi)}</dd></div></dl>
    <div class="chart-bar" style="margin:18px 0 10px"><label class="row" for="opt-expiry">Expires <select id="opt-expiry" data-change="optExpiry" style="width:auto">${list.map((d) => html`<option value="${d}" ${d === expiry ? 'selected' : ''}>${longDate(d)}</option>`)}</select></label>${segmented('optSide', [['calls', 'Calls'], ['puts', 'Puts']], side, 'Calls or puts')}</div>
    <div id="opt-chain">${loading('Getting the chain')}</div><div id="opt-iv"></div><p class="disclaimer">Prices are from Yahoo Finance and delayed. For learning, not for placing orders.</p>`);
  loadChain();
}
async function loadChain() {
  const mine = ++ticket, key = `${sym}|${expiry}`;
  const hit = cache.get(key);
  if (hit && Date.now() - hit.at < 120000) chain = hit.d;
  else {
    render('#opt-chain', loading('Getting the chain'));
    try { chain = await api.get(`/api/options/chain/${seg(sym)}/${seg(expiry)}`); cache.set(key, { at: Date.now(), d: chain }); } catch (e) { if (mine === ticket && $('#opt-chain')) { chain = null; render('#opt-chain', failed(e, 'optChainRetry')); $('#opt-iv').replaceChildren(); } return; }
  }
  if (mine !== ticket || !$('#opt-chain')) return;
  chainTable(); smile();
}
const COLS = [['strike', 'strike', 'Strike'], ['lastPrice', null, 'Last'], ['bid', null, 'Bid'], ['ask', null, 'Ask'], ['volume', null, 'Volume'], ['openInterest', 'oi', 'Open'], ['impliedVolatility', 'iv', 'IV']];
function chainTable() {
  const rows = chain?.[side] || [];
  if (!rows.length) { render('#opt-chain', html`<p class="muted">No ${side} are listed for this date.</p>`); return; }
  const [k, dir] = sort, v = (r) => r[k] ?? -Infinity;
  const list = [...rows].sort((a, b) => (dir === 'asc' ? v(a) - v(b) : v(b) - v(a)));
  render('#opt-chain', html`<p class="fine" style="margin-bottom:6px"><i class="key" style="background:var(--amber)"></i>Shaded rows are ${term('itm', 'in the money')}. Select a heading to sort.</p><div class="scroll-x chain-box" tabindex="0" role="region" aria-label="${side} for ${longDate(expiry)}"><table class="tbl chain"><thead><tr>${COLS.map(([c, , n]) => html`<th scope="col" ${c === k ? (dir === 'asc' ? html`aria-sort="ascending"` : html`aria-sort="descending"`) : ''}><button type="button" data-click="optSort" data-col="${c}">${n}${c === k ? (dir === 'asc' ? ' ▲' : ' ▼') : ''}</button></th>`)}</tr></thead><tbody>${list.map((r) => html`<tr class="${r.inTheMoney ? 'itm' : ''}"><td>${dec(r.strike)}</td><td>${dec(r.lastPrice)}</td><td>${dec(r.bid)}</td><td>${dec(r.ask)}</td><td>${r.volume ? count(r.volume) : '—'}</td><td>${r.openInterest ? count(r.openInterest) : '—'}</td><td>${isNum(r.impliedVolatility) ? pct(r.impliedVolatility * 100) : '—'}</td></tr>`)}</tbody></table></div>`);
}
function smile() {
  const ok = (l) => (l || []).filter((r) => isNum(r.strike) && isNum(r.impliedVolatility) && r.impliedVolatility > 0).sort((a, b) => a.strike - b.strike);
  const c = ok(chain.calls), p = ok(chain.puts);
  if (c.length + p.length < 3) { $('#opt-iv').replaceChildren(); return; }
  render('#opt-iv', html`<section class="sec"><h3>${term('iv')} by strike</h3><p class="fine">The curve usually bends up at the ends, because people pay extra for protection against big moves.</p><div id="opt-iv-chart" class="plot plot-s" style="height:230px"></div></section>`);
  const tr = (l, name, color, dash, symbol) => ({ x: l.map((r) => r.strike), y: l.map((r) => r.impliedVolatility * 100), name, type: 'scatter', mode: 'lines+markers', line: { color, width: 2, dash }, marker: { size: 6, symbol }, hovertemplate: `${name} %{y:.1f}%<extra></extra>` });
  plot('opt-iv-chart', (k) => ({ data: [tr(c, 'Calls', k.series[0], 'solid', 'circle'), tr(p, 'Puts', k.series[1], 'dash', 'square')].filter((t) => t.x.length), layout: { xaxis: { tickprefix: '$', nticks: small() ? 5 : 9 }, yaxis: { ticksuffix: '%' }, showlegend: true, margin: { l: 48, r: 12, t: 30, b: 30 } } }), `Implied volatility by strike for ${longDate(expiry)}`);
}

// Strategy guide
const TYPES = ['All', 'Income', 'Directional', 'Volatility', 'Hedging', 'Arbitrage'];
const biasWord = { positive: 'positive', negative: 'negative', neutral: 'about zero' };
export const ivNeed = (s) => (s.ivr_min != null ? `IV level ${s.ivr_min} or more` : s.ivr_max != null ? `IV level ${s.ivr_max} or less` : 'any IV');
const facts = (h, rows) => html`<div><h4>${h}</h4><dl>${rows.map(([a, b]) => html`<dt>${a}</dt><dd>${b}</dd>`)}</dl></div>`;
function guide(openId) {
  const list = OPTIONS_STRATEGIES.filter((s) => filter === 'All' || s.type === filter);
  render('#opt-body', html`<div class="row">${TYPES.map((t) => html`<button type="button" class="tag" data-click="osFilter" data-type="${t}" aria-pressed="${t === filter ? 'true' : 'false'}">${t}</button>`)}</div><div class="os" style="margin-top:8px">${list.length ? list.map((s) => html`<details id="os-${s.id}" ${s.id === openId ? 'open' : ''}><summary><h3>${s.name}</h3><span class="tag">${s.type}</span> ${riskTag(s)} <span class="tag">${s.legs} ${s.legs === 1 ? 'leg' : 'legs'}</span><p>${s.description}</p></summary>
    <div class="facts">${facts('When to enter', [['Signal', s.entry_signal], ['RSI', s.rsi_signal], ['Trend', s.trend_requirement.replace(/_/g, ' ').replace('200sma', '200-day average')], ['Options are', { high: 'expensive (high IV)', low: 'cheap (low IV)', any: 'either' }[s.iv_regime]], ['Needs', ivNeed(s)], ['Days to expiry', s.dte_entry]])}
      ${facts('Risk', [['Most to gain', s.max_gain], ['Most to lose', s.max_loss], ['Break-even', s.breakeven], ['Cut losses', s.stop_loss_rule]])}
      ${facts('Managing it', [['Take profit', `${s.profit_target_pct}%`], ['Close by', `${s.dte_exit} days left`], ['Rolling', s.rolling_rule], ['Best market', s.market_condition], ['Around earnings', s.earnings_play ? 'yes' : 'no']])}
      ${facts('Size and sensitivity', [['Most of account', `${s.capital_pct_max}%`], ['Capital', s.capital_tier], ['Margin', s.margin_required ? 'needed' : 'not needed'], [term('delta'), s.delta_target], [term('theta'), biasWord[s.theta_bias] || s.theta_bias], [term('vega'), biasWord[s.vega_bias] || s.vega_bias], [term('gamma'), biasWord[s.gamma_bias] || s.gamma_bias]])}</div></details>`) : html`<p class="muted">Nothing in this group.</p>`}</div>`);
  if (openId) { const el = $(`#os-${openId}`); el?.scrollIntoView({ block: 'start' }); $('summary', el)?.focus({ preventScroll: true }); }
}
function quiz() {
  runQuiz(render('#opt-body', html`<div id="opt-quiz"></div>`).firstElementChild, OPT_QUIZ_QUESTIONS, (a) => {
    render('#opt-quiz', html`<p>The five closest to your answers.</p>${matchList(rankOptions(a).slice(0, 5), (r) => html`<button type="button" class="btn" data-click="osView" data-id="${r.id}">View details</button>`)}<div class="dlg-foot"><button type="button" class="btn" data-click="optQuizAgain">Start over</button></div>`);
    $('#opt-quiz .btn').focus();
  });
}
on('click', {
  optSub: (el) => { press(el); go(el.dataset.key); }, optRetry: () => chainPane(), optChainRetry: () => loadChain(), optQuizAgain: () => quiz(),
  optSide: (el) => { side = el.dataset.key; press(el); if (chain) chainTable(); },
  optSort: (el) => { const c = el.dataset.col; sort = sort[0] === c ? [c, sort[1] === 'asc' ? 'desc' : 'asc'] : [c, c === 'strike' ? 'asc' : 'desc']; chainTable(); $(`#opt-chain [data-col="${c}"]`)?.focus(); },
  osFilter: (el) => { filter = el.dataset.type; guide(); $(`[data-click=osFilter][data-type="${filter}"]`)?.focus(); },
  osView: (el) => { filter = 'All'; sub = 'guide'; ticket++; $$('[data-click=optSub]').forEach((b) => b.setAttribute('aria-pressed', b.dataset.key === 'guide')); guide(el.dataset.id); },
});
on('change', { optExpiry: (el) => { expiry = el.value; loadChain(); } });
