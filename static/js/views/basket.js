// Momentum basket: hold the strongest few of a list, swap monthly
import { api } from '../core/api.js';
import { $, formValues, html, on, render } from '../core/dom.js';
import { S, cleanSymbol } from '../core/state.js';
import { isNum, longDate, money, pct, signedPct, today, yearsAgo } from '../core/format.js';
import { term } from '../core/glossary.js';
import { busy, dataTable, empty, failed, loading, toast, warnings } from '../core/ui.js';
import { evidence, lineChart, metricsTable, monthly } from './backtest.js';

let last = null;
export function mount(el) {
  const v = last?.form || {};
  render(el, html`<form class="controls" data-submit="runBasket"><div class="field wide" style="grid-column:1/-1"><label for="bk-symbols">Tickers to choose from</label><input id="bk-symbols" name="symbols" class="sym-in" autocomplete="off" placeholder="Leave empty to use your watchlist (${S.watchlist.length})" value="${v.symbols || ''}"></div>
    <div class="field"><label for="bk-k">Hold the top</label><input id="bk-k" name="top_k" type="number" min="1" max="20" step="1" required value="${v.top_k ?? 3}"></div>
    <div class="field"><label for="bk-start">From</label><input id="bk-start" name="start" type="date" required max="${today()}" value="${v.start || yearsAgo(2)}"></div><div class="field"><label for="bk-end">To</label><input id="bk-end" name="end" type="date" required max="${today()}" value="${v.end || today()}"></div>
    <div class="field"><label for="bk-bps">Cost per trade (${term('bps', 'bps')})</label><input id="bk-bps" name="cost_bps" type="number" min="0" max="200" value="${v.cost_bps ?? 10}"></div><div class="field"><label for="bk-vol">${term('voltarget')}, %</label><input id="bk-vol" name="vol_target" type="number" min="1" max="100" step="any" placeholder="Off" value="${v.vol_target ?? ''}"></div>
    <button class="btn btn-main" id="bk-run">Run basket</button></form>
    <div id="bk-result" aria-live="polite">${last ? '' : empty('Do last year’s winners keep winning?', 'Each month this buys the stocks with the best return over the past year, leaving out the latest month, and sells the rest. It works better with ten or more tickers.')}</div>`);
  if (last) draw(last.r);
}
async function run(f) {
  const v = formValues(f);
  const symbols = v.symbols ? [...new Set(v.symbols.split(/[\s,;]+/).map(cleanSymbol).filter(Boolean))] : null;
  if (v.start >= v.end) { toast('The start date has to be before the end date.', 'error'); return; }
  await busy($('#bk-run'), 'Running', async () => {
    render('#bk-result', loading('Rebuilding the basket month by month. A long list can take a minute.'));
    try {
      const r = await api.post('/api/backtest/basket', { symbols, top_k: v.top_k, start: v.start, end: v.end, cost_bps: v.cost_bps ?? 0, vol_target: v.vol_target }, { timeout: 180000 });
      last = { r, form: v };
      if ($('#bk-result')) draw(r);
    } catch (e) { render('#bk-result', failed(e)); }
  });
}
function draw(r) {
  const scale = (a) => { const b = (a || []).find(isNum) || 1; return (a || []).map((x) => (isNum(x) ? (x / b) * 100 : null)); };
  const a = scale(r.strategy), e = scale(r.equal_weight), s = scale(r.spy), end = (x) => x.filter(isNum).at(-1) - 100;
  render('#bk-result', html`<p class="verdict">The basket returned ${signedPct(end(a))}. Owning all of them equally returned ${signedPct(end(e))}, and the S&P 500 fund ${signedPct(end(s))}.</p>${warnings(r.warnings)}
    ${evidence(r.bootstrap, r.psr, 'owning all of them equally', 'the basket')}
    <section class="sec"><h2>Growth of $100</h2><div id="bk-chart" class="plot"></div>${dataTable('Show month ends as a table', ['Date', 'Basket', 'All equally', 'SPY'], monthly(r.dates, a, e, s).map(([d, ...n]) => [d, ...n.map((x) => money(x))]))}</section>
    <section class="sec"><h2>Return and risk</h2>${metricsTable([['Basket', r.metrics?.strategy], ['All equally', r.metrics?.equal_weight], ['SPY', r.metrics?.spy]])}</section>
    <section class="sec"><div class="sec-head"><h2>What it held</h2>${isNum(r.turnover_annual) ? html`<p>${term('turnover')} of about ${pct(r.turnover_annual, 0)} a year</p>` : ''}</div><div class="scroll-x" style="max-height:420px;overflow:auto" tabindex="0" role="region" aria-label="Monthly holdings"><table class="tbl"><thead><tr><th scope="col">Date</th><th scope="col" class="l">Holdings</th><th scope="col">Replaced</th></tr></thead><tbody>${(r.rebalances || []).slice().reverse().map((b) => html`<tr><td class="l">${longDate(b.date)}</td><td class="l">${b.holdings.length ? b.holdings.join(', ') : 'Cash'}</td><td>${pct(b.turnover, 0)}</td></tr>`)}</tbody></table></div></section>
    <p class="disclaimer">The fair comparison is owning the whole list equally, because you chose the list. See ${term('survivorship', 'survivorship bias')}. Hypothetical results, not financial advice.</p>`);
  lineChart('bk-chart', r.dates, [['Basket', a, 0], ['All equally', e, 1], ['SPY', s, 'm']], { label: `Growth of $100. Basket ${signedPct(end(a))}, all equally ${signedPct(end(e))}, SPY ${signedPct(end(s))}` });
}
on('submit', { runBasket: (f) => run(f) });
