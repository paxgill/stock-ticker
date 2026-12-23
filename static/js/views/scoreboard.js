import { api } from '../core/api.js';
import { $, html, on, render } from '../core/dom.js';
import { S, listen } from '../core/state.js';
import { count, dec, isNum, move, pct, signedPct } from '../core/format.js';
import { term } from '../core/glossary.js';
import { aiFill } from '../core/ai.js';
import { busy, empty, failed, icon, loading, notice, rangeBar, segmented, signalBadge, toast } from '../core/ui.js';
import { openTimeMachine } from '../dialogs/timemachine.js';

const H = [[1, '1 day'], [5, '1 week'], [10, '2 weeks'], [20, '1 month']];
export const hName = (h) => H.find(([k]) => k === Number(h))?.[1] || `${h} days`;
let horizon = 20, bench = 'spy', data = null, ticket = 0;
const fr = (v, d = 1) => (isNum(v) ? signedPct(v * 100, d) : '—');
const fmove = (v) => (isNum(v) ? move(v, fr(v)) : '—');

export function show(el) {
  render(el, html`<header class="page-head"><div><h1>Scoreboard</h1><p>Whether this app’s past signals were followed by the moves they suggested.</p></div>
    <div class="row">${segmented('sbHorizon', H, horizon, 'Time after the signal')}<button type="button" class="btn" data-click="sbBench" aria-pressed="${bench === 'spy' ? 'true' : 'false'}">${bench === 'spy' ? 'Against SPY' : 'Raw returns'}</button><button type="button" class="btn" data-click="backfill" title="Fills in missing days. Safe to run again.">${icon('refresh', 16)} Backfill</button></div></header><div id="scoreboard-content"></div>`);
  load();
}
async function load() {
  const mine = ++ticket;
  if (!$('#scoreboard-content').firstChild) render('#scoreboard-content', loading('Adding up past signals'));
  try {
    const r = await api.get(`/api/scoreboard?horizon=${horizon}&benchmark=${bench}`);
    if (mine !== ticket || S.view !== 'scoreboard') return;
    data = r;
    if (r.empty) render('#scoreboard-content', empty('No signal history yet', 'Replay the last six months to see how the signals on your watchlist have done.', html`<button type="button" class="btn btn-main" id="sb-backfill-btn" data-click="backfill">Backfill 6 months</button>`));
    else draw();
  } catch (e) { if (mine === ticket) render('#scoreboard-content', failed(e, 'sbRetry')); }
}
const VERDICT = {
  positive: 'Higher scores were followed by higher returns, by more than chance usually explains.',
  negative: 'Higher scores were followed by lower returns. In this period the signals pointed the wrong way.',
  not_distinguishable: 'So far the signals cannot be told apart from chance.',
  too_few: 'There is too little independent history to judge yet.',
};
function draw() {
  const d = data, h = d.horizon, x = (d.cross_sectional_ic || {})[h] || {};
  const verdict = VERDICT[x.verdict] || (x.ic == null ? 'There is too little history to judge yet.' : VERDICT.not_distinguishable);
  render('#scoreboard-content', html`<div class="evidence" style="padding-top:0"><div><p class="verdict">${verdict}</p><p>${!x.n_dates ? (d.per_ticker || []).some((p) => p.rank_ic?.n) ? html`Comparing scores across stocks takes at least five tickers. Until then, look at each one below and read little into it.` : html`Signals need time to play out, and none has done so over ${hName(h)} yet. <button type="button" class="link" data-click="backfill">Replay the last six months</button> to see results now.` : html`${term('ic', 'Rank IC')} of <b class="num">${isNum(x.ic) ? dec(x.ic, 3) : '—'}</b> from ${count(x.n_dates || 0)} dates${isNum(x.n_effective) ? html`, worth about ${dec(x.n_effective, 0)} ${term('neff', 'independent samples')}` : ''}.`}</p></div>
      <div><div class="lbl">Rank IC, ${hName(h)} later</div>${isNum(x.ic_low) ? rangeBar({ low: x.ic_low, high: x.ic_high, point: x.ic, min: -0.3, max: 0.3, fmt: (v) => dec(v, 2), label: 'Range for the Rank IC' }) : html`<p class="muted">No range yet. At least five tickers are needed.</p>`}<p class="fine" style="margin-top:8px">The bar is the range the true value plausibly sits in. If it touches 0, there may be nothing there.</p></div></div>
    ${notice('You picked this watchlist, so it leans toward stocks that did well. Counts are shown as n because small ones swing a lot. The next-open return is the one you could really have had.')}
    ${S.aiEnabled ? html`<button type="button" class="btn" data-click="sbExplain">Explain my signal accuracy</button><div id="sb-postmortem"></div>` : ''}
    <section class="sec"><h2>By ticker</h2><div class="scroll-x"><table class="tbl stack sb-table"><thead><tr><th scope="col">Ticker</th><th scope="col" class="l">Now</th><th scope="col">${term('ic')}</th><th scope="col">${term('hitrate')}</th><th scope="col">Beat SPY</th><th scope="col">Average ${hName(h)} return</th><th scope="col">${term('nextopen', 'From next open')}</th><th scope="col" class="l">Price and signals</th></tr></thead><tbody>${(d.per_ticker || []).map((p) => {
      const sym = html`<button type="button" class="sym-btn" data-click="history" data-sym="${p.symbol}">${p.symbol}</button>`;
      if (p.no_data) return html`<tr><td class="l">${sym}</td><td colspan="7" class="l full muted">No history yet. Run a backfill.</td></tr>`;
      const f = (p.fwd || {})[h] || {};
      return html`<tr><td class="l">${sym}${p.low_sample ? html`<small>few samples</small>` : ''}</td><td class="l" data-l="Now">${p.latest ? signalBadge(p.latest.signal) : '—'}</td><td data-l="Rank IC">${dec(p.rank_ic?.ic, 2)} <small>n=${p.rank_ic?.n ?? 0}</small></td><td data-l="Hit rate">${pct(p.hit_abs?.rate, 0)} <small>n=${p.hit_abs?.n ?? 0}</small></td><td data-l="Beat SPY">${d.benchmark === 'spy' ? pct(p.hit_rel?.rate, 0) : '—'}</td><td data-l="${hName(h)} return">${fmove(f.cc)}</td><td data-l="Next open">${fmove(f.no)}</td><td class="l full">${spark(p.sparkline, p.symbol)}</td></tr>`;
    })}</tbody></table></div></section>
    <div class="two sec"><section><h2>By signal</h2><table class="tbl"><thead><tr><th scope="col">Signal</th><th scope="col">Average return</th><th scope="col">n</th></tr></thead><tbody>${['BUY', 'SELL', 'HOLD'].map((t) => { const r = (d.by_type || {})[t]; return html`<tr><td class="l">${signalBadge(t)}</td><td>${r ? fmove(r.avg_ret) : '—'}</td><td>${r ? count(r.n) : 0}</td></tr>`; })}</tbody></table><p class="fine" style="margin-top:8px">Overall hit rate ${pct(d.overall_hit_abs?.rate, 0)}, n=${d.overall_hit_abs?.n ?? 0}. A stock market that rises makes every Buy look good, so compare Buy with Hold.</p></section>
      <section><h2>By ${term('regime', 'market regime')}</h2><table class="tbl"><thead><tr><th scope="col">Regime</th><th scope="col">${term('hitrate')}</th><th scope="col">Average return</th></tr></thead><tbody>${Object.entries(d.by_regime || {}).map(([k, r]) => html`<tr><td class="l">${k}</td><td>${pct(r.hit?.rate, 0)} <small>n=${r.hit?.n ?? 0}</small></td><td>${fmove(r.avg_ret)}</td></tr>`)}</tbody></table></section></div>
    <p class="disclaimer">${d.disclaimer || ''} ${d.survivorship_note || ''}</p>`);
}
// Price line with hollow buy and solid sell marks
function spark(points, sym) {
  const p = (points || []).filter((q) => isNum(q.price));
  if (p.length < 2) return html`<span class="muted">—</span>`;
  const w = 170, h = 36, lo = Math.min(...p.map((q) => q.price)), hi = Math.max(...p.map((q) => q.price));
  const x = (i) => (4 + (i / (p.length - 1)) * (w - 8)).toFixed(1), y = (v) => (h - 4 - ((v - lo) / (hi - lo || 1)) * (h - 8)).toFixed(1);
  const flips = p.map((q, i) => ({ ...q, i })).filter((q, i, a) => q.signal !== 'HOLD' && q.signal !== a[i - 1]?.signal);
  return html`<svg class="spark" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-label="${sym} price with ${flips.length} signal changes marked"><path d="${p.map((q, i) => `${i ? 'L' : 'M'}${x(i)},${y(q.price)}`).join('')}" fill="none" stroke="var(--ink-3)" stroke-width="1.2"/>${flips.map((q) => html`<circle cx="${x(q.i)}" cy="${y(q.price)}" r="3" fill="${q.signal === 'BUY' ? 'var(--page)' : 'var(--down)'}" stroke="${q.signal === 'BUY' ? 'var(--up)' : 'var(--down)'}" stroke-width="1.6"/>`)}</svg>`;
}
on('click', {
  sbHorizon: (el) => { horizon = Number(el.dataset.key); show($('#view-scoreboard')); $(`#view-scoreboard [data-click=sbHorizon][data-key="${horizon}"]`)?.focus(); },
  sbBench: () => { bench = bench === 'spy' ? 'none' : 'spy'; show($('#view-scoreboard')); $('#view-scoreboard [data-click=sbBench]')?.focus(); },
  sbRetry: () => { $('#scoreboard-content').replaceChildren(); load(); },
  history: (el) => openTimeMachine(el.dataset.sym),
  backfill: (el) => busy(el, 'Replaying six months', async () => {
    try {
      const r = await api.post('/api/scoreboard/backfill', { lookback_days: 180 }, { timeout: 300000 });
      toast(`Added ${count(r.created)} past signals for ${r.symbols?.length ?? 0} tickers.`, 'ok');
      if (S.view === 'scoreboard') await load();
    } catch (e) { toast(e.message, 'error'); }
  }),
  sbExplain: (el) => { const { cross_sectional_ic, by_type, by_regime, overall_hit_abs, overall_hit_rel } = data; aiFill('sb-postmortem', () => api.post('/api/ai/scoreboard-postmortem', { stats: { cross_sectional_ic, by_type, by_regime, overall_hit_abs, overall_hit_rel, horizon: data.horizon }, force: el.dataset.force === '1' }), 'sbExplain'); },
});
listen('watchlist', () => { data = null; });
