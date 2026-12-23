import { api } from '../core/api.js';
import { $, formValues, html, on, render } from '../core/dom.js';
import { S, cleanSymbol, listen } from '../core/state.js';
import { count, dec, isNum, longDate, money, pct, plural, signedPct, today, tone, yearsAgo, price } from '../core/format.js';
import { term } from '../core/glossary.js';
import { aiFill } from '../core/ai.js';
import { plot, small } from '../core/charts.js';
import { busy, dataTable, empty, failed, loading, press, rangeBar, segmented, toast, warnings } from '../core/ui.js';
import * as basket from './basket.js';

let mode = 'single', last = null, form = null;
export function show(el) {
  if (el.firstChild && form === formKey()) return;
  form = formKey();
  render(el, html`<header class="page-head"><div><h1>Backtest</h1><p>Replays a strategy on past prices, one day at a time, using only what was known on each day.</p></div>
    ${segmented('btMode', [['single', 'One stock'], ['basket', 'Momentum basket']], mode, 'Kind of backtest')}</header>
    <p class="notice">These results are hypothetical. No money was traded, and past results do not tell you what comes next.</p><div id="bt-body"></div>`);
  drawMode();
}
const formKey = () => `${S.profiles.map((p) => `${p.id}${p.name}${p.is_active}`).join()}|${S.watchlist.length > 0}`;
function drawMode() { if (mode === 'basket') basket.mount($('#bt-body')); else mountSingle(); }

function mountSingle() {
  const v = last?.form || {};
  const pick = (val, text) => html`<option value="${val}" ${v.pick === val ? 'selected' : ''}>${text}</option>`;
  render('#bt-body', html`<form class="controls" data-submit="runBacktest"><div class="field lead"><label for="bt-symbol">Ticker</label><input id="bt-symbol" name="symbol" class="sym-in" required maxlength="16" autocomplete="off" value="${v.symbol || S.watchlist[0]?.symbol || ''}"></div>
    <div class="field wide"><label for="bt-profile">Strategy</label><select id="bt-profile" name="pick">${pick('', 'Active profile')}${S.profiles.length ? html`<optgroup label="Your profiles">${S.profiles.map((p) => pick(`profile:${p.id}`, `${p.name}${p.is_active ? ' (active)' : ''}`))}</optgroup>` : ''}${S.researchPresets.length ? html`<optgroup label="Research presets">${S.researchPresets.map((p) => pick(`preset:${p.key}`, p.name))}</optgroup>` : ''}</select></div>
    <div class="field"><label for="bt-start">From</label><input id="bt-start" name="start" type="date" required max="${today()}" value="${v.start || yearsAgo(2)}"></div><div class="field"><label for="bt-end">To</label><input id="bt-end" name="end" type="date" required max="${today()}" value="${v.end || today()}"></div>
    <div class="field"><label for="bt-bps">Cost per trade (${term('bps', 'bps')})</label><input id="bt-bps" name="cost_bps" type="number" min="0" max="200" step="1" value="${v.cost_bps ?? 5}"></div>
    <button class="btn btn-main" id="bt-run">Run backtest</button></form><div id="bt-result" aria-live="polite">${last ? '' : empty('No backtest yet', 'Pick a ticker and a strategy, then run it. One stock and up to three years at a time.')}</div>`);
  if (last) drawResult(last.bt);
}

async function run(f) {
  const v = formValues(f);
  v.symbol = cleanSymbol(v.symbol);
  if (!v.symbol) { toast('Enter a ticker to backtest.', 'error'); return; }
  if (v.start >= v.end) { toast('The start date has to be before the end date.', 'error'); return; }
  const body = { symbol: v.symbol, start: v.start, end: v.end, cost_bps: v.cost_bps ?? 0 };
  if (v.pick.startsWith('preset:')) body.preset_key = v.pick.slice(7);
  else if (v.pick.startsWith('profile:')) body.profile_id = Number(v.pick.slice(8));
  await busy($('#bt-run'), 'Running', async () => {
    render('#bt-result', loading('Replaying each day. This can take half a minute.'));
    try {
      const bt = await api.post('/api/backtest', body);
      last = { bt, form: v };
      if ($('#bt-result')) drawResult(bt);
    } catch (e) { render('#bt-result', failed(e)); }
  });
}

// Plain sentence for the confidence range
export function edgeVerdict(b, against, what = 'the strategy') {
  if (!b || !isNum(b.excess_cagr_low)) return ['There is not enough history to say how reliable this is.', false];
  if (b.excess_cagr_low > 0) return [`In this period ${what} beat ${against} by more than luck usually explains.`, true];
  if (b.excess_cagr_high < 0) return [`In this period ${what} did worse than ${against}, by more than bad luck usually explains.`, true];
  return [`This test cannot tell ${what} apart from ${against}. The range includes zero.`, false];
}
export const evidence = (b, psr, against, what) => {
  const [line] = edgeVerdict(b, against, what);
  return html`<section class="sec"><h2>How sure can you be</h2><div class="evidence"><div><p class="verdict">${line}</p><p>${isNum(b?.excess_cagr_low) ? html`${term('bootstrap', `${b.level || 90}% range`)} from ${count(b.n)} reshuffles of the same period. Trying many settings and keeping the best one would make even a good range misleading.` : 'Try a longer period.'}</p></div>
    <div>${isNum(b?.excess_cagr_low) ? html`<div class="lbl">Yearly return compared with ${against}, points</div>${rangeBar({ low: b.excess_cagr_low, high: b.excess_cagr_high, fmt: (x) => signedPct(x, 0), label: `Yearly return compared with ${against}` })}` : ''}
    ${isNum(b?.sharpe_low) ? html`<div class="lbl" style="margin-top:14px">${term('sharpe')}</div>${rangeBar({ low: b.sharpe_low, high: b.sharpe_high, fmt: (x) => dec(x, 1), min: -2, max: 2, label: 'Sharpe ratio' })}` : ''}
    ${isNum(psr) ? html`<p class="fine" style="margin-top:12px">${term('psr')}: <b class="num">${pct(psr <= 1 ? psr * 100 : psr, 0)}</b></p>` : ''}</div></div></section>`;
};
const ROWS = [['cagr', 'cagr', (x) => signedPct(x)], ['volatility', 'volatility', (x) => pct(x)], ['sharpe', 'sharpe', (x) => dec(x)], ['sortino', 'sortino', (x) => dec(x)], ['calmar', 'calmar', (x) => dec(x)], ['max_drawdown', 'drawdown', (x) => pct(isNum(x) ? -Math.abs(x) : x)]];
export const metricsTable = (cols) => html`<div class="scroll-x"><table class="tbl"><thead><tr><th scope="col">Measure</th>${cols.map(([n]) => html`<th scope="col">${n}</th>`)}</tr></thead><tbody>${ROWS.map(([k, t, f]) => html`<tr><td class="l">${term(t, k === 'max_drawdown' ? 'Worst drawdown' : undefined)}</td>${cols.map(([, m]) => html`<td>${f(m?.[k])}</td>`)}</tr>`)}</tbody></table></div>`;

export function lineChart(id, x, lines, { suffix = '', label, fill = false } = {}) {
  plot(id, (c) => ({
    data: lines.map(([name, y, i]) => ({ x, y, name, type: 'scatter', mode: 'lines', fill: fill ? 'tozeroy' : 'none', fillcolor: fill ? `${c.series[0]}30` : undefined, line: { width: i === 'm' ? 1.5 : 2, color: i === 'm' ? c.muted : c.series[i], dash: i === 'm' ? 'dot' : i === 1 && !fill ? 'dash' : 'solid' }, hovertemplate: `${name} %{y:.1f}${suffix}<extra></extra>` })),
    layout: { showlegend: lines.length > 1, xaxis: { type: 'date', nticks: small() ? 4 : 8 }, yaxis: { ticksuffix: suffix, zeroline: fill }, margin: { l: 48, r: 12, t: lines.length > 1 ? 30 : 8, b: 30 } },
  }), label);
}
export const monthly = (dates, ...cols) => { const seen = new Map(); dates.forEach((d, i) => seen.set(d.slice(0, 7), i)); return [...seen.values()].map((i) => [dates[i], ...cols.map((c) => c[i])]); };

function drawResult(bt) {
  const s = bt.stats || {}, diff = (s.total_return_pct ?? 0) - (s.buy_hold_return_pct ?? 0);
  const pf = s.profit_factor_infinite ? html`No losses<small class="muted">nothing to divide by</small>` : dec(s.profit_factor);
  const curve = bt.equity_curve || [], dates = curve.map((p) => p.date);
  const strat = curve.map((p) => p.strategy * 100), hold = curve.map((p) => p.buy_hold * 100);
  const dd = (bt.drawdown_curve || []).map((d) => (typeof d === 'object' && d ? d.strategy ?? d.value ?? d.drawdown : d)).map((v) => (isNum(v) ? -Math.abs(v) : null));
  render('#bt-result', html`<p class="verdict" id="bt-headline">${bt.symbol}: the strategy returned ${signedPct(s.total_return_pct)}. Buying and holding returned ${signedPct(s.buy_hold_return_pct)}.</p>
    <p class="fine">${bt.profile_name || 'Active profile'}, ${longDate(bt.start)} to ${longDate(bt.end)}, ${bt.cost_bps ? `${count(bt.cost_bps)} bps per side` : 'no trading costs'}</p>${warnings(bt.warnings)}
    <dl class="stats" style="margin-top:16px"><div><dt>Against buy and hold</dt><dd class="${tone(diff)}">${signedPct(diff)}</dd></div><div><dt>Trades</dt><dd>${count(s.trades)}</dd></div><div><dt>${term('hitrate')}</dt><dd>${pct(s.hit_rate, 0)}</dd></div><div><dt>${term('profitfactor')}</dt><dd>${pf}</dd></div><div><dt>${term('drawdown', 'Worst drawdown')}</dt><dd>${pct(isNum(s.max_drawdown_pct) ? -Math.abs(s.max_drawdown_pct) : null)}</dd></div><div><dt>${term('exposure')}</dt><dd>${pct(s.exposure_pct, 0)}</dd></div></dl>
    ${bt.bootstrap || isNum(bt.psr) ? evidence(bt.bootstrap, bt.psr, 'buy and hold') : ''}
    ${curve.length ? html`<section class="sec"><h2>Growth of $100</h2><div id="bt-equity-chart" class="plot"></div>${dataTable('Show month ends as a table', ['Date', 'Strategy', 'Buy and hold'], monthly(dates, strat, hold).map(([d, a, b]) => [d, money(a), money(b)]))}</section>` : ''}
    ${dd.length ? html`<section class="sec"><h2>${term('drawdown', 'Drawdown')} from the last high</h2><div id="bt-dd-chart" class="plot plot-s"></div></section>` : ''}
    ${bt.metrics ? html`<section class="sec"><h2>Return and risk</h2>${metricsTable([['Strategy', bt.metrics.strategy], ['Buy and hold', bt.metrics.benchmark]])}</section>` : ''}
    <section class="sec"><h2>${plural(bt.trades?.length || 0, 'trade')}</h2>${bt.trades?.length ? html`<div class="scroll-x"><table class="tbl stack bt-table"><thead><tr><th scope="col">Bought</th><th scope="col">At</th><th scope="col" class="l">Sold</th><th scope="col">At</th><th scope="col">Return</th><th scope="col" class="l">Why it sold</th></tr></thead><tbody>${bt.trades.map((t) => html`<tr><td class="l">${longDate(t.entry_date)}</td><td data-l="Bought at">${price(t.entry_price)}</td><td class="l" data-l="Sold">${longDate(t.exit_date)}</td><td data-l="Sold at">${price(t.exit_price)}</td><td data-l="Return" class="${tone(t.return_pct)}">${signedPct(t.return_pct, 2)}</td><td class="l" data-l="Why">${{ stop: 'Hit the stop', signal: 'Sell signal', 'end-of-test': 'Test ended' }[t.exit_reason] || t.exit_reason}</td></tr>`)}</tbody></table></div>` : html`<p class="muted">The strategy never bought in this period, so there is nothing to judge.</p>`}</section>
    ${S.aiEnabled ? html`<section class="sec"><button type="button" class="btn" data-click="btExplain">Explain these results</button><div id="bt-postmortem"></div></section>` : ''}<p class="disclaimer">${bt.disclaimer || ''}</p>`);
  if (curve.length) lineChart('bt-equity-chart', dates, [['Strategy', strat, 0], ['Buy and hold', hold, 'm']], { label: `Growth of $100. Strategy ends at ${money(strat.at(-1))}, buy and hold at ${money(hold.at(-1))}` });
  if (dd.length) lineChart('bt-dd-chart', dates.slice(-dd.length), [['Below last high', dd, 0]], { suffix: '%', fill: true, label: `Strategy drawdown, worst ${pct(Math.min(...dd.filter(isNum)))}` });
}
on('submit', { runBacktest: (f) => run(f) });
on('click', {
  btMode: (el) => { mode = el.dataset.key; press(el); drawMode(); },
  btExplain: (el) => aiFill('bt-postmortem', () => api.post('/api/ai/backtest-postmortem', { stats: last.bt.stats, trades: last.bt.trades, force: el.dataset.force === '1' }), 'btExplain'),
});
listen('watchlist', () => { form = null; }); listen('profile', () => { form = null; });
