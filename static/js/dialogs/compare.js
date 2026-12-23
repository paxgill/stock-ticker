import { api } from '../core/api.js';
import { $, html, on, render } from '../core/dom.js';
import { S } from '../core/state.js';
import { isNum, signedPct } from '../core/format.js';
import { dataTable, dialog, failed, press, segmented, toast } from '../core/ui.js';
import { plot } from '../core/charts.js';
import { monthly } from '../views/backtest.js';

let sel = null, range = '1Y', ticket = 0;
export function openCompare() {
  if (!S.watchlist.length) { toast('Add tickers to your watchlist first.', 'error'); return; }
  sel = (sel || []).filter((s) => S.watchlist.some((t) => t.symbol === s));
  if (!sel.length) sel = S.watchlist.slice(0, 2).map((t) => t.symbol);
  dialog('compare-dialog', { title: 'Compare', size: 'dlg-l', body: html`<div class="chart-bar">${segmented('cmpRange', ['1M', '3M', '6M', '1Y'].map((r) => [r, r]), range, 'Period')}<span class="fine">Change since the start of the period. Up to four tickers.</span></div>
    <div class="picker" id="cmp-picker"></div><div id="cmp-body"></div>` });
  picker(); run();
}
const picker = () => render('#cmp-picker', html`${S.watchlist.map((t) => html`<label class="pill"><input type="checkbox" data-change="cmpPick" value="${t.symbol}" ${sel.includes(t.symbol) ? 'checked' : ''}>${t.symbol}</label>`)}`);
async function run() {
  const mine = ++ticket;
  if (!sel.length) { render('#cmp-body', html`<p class="muted">Pick at least one ticker.</p>`); return; }
  try {
    const r = await api.post('/api/compare', { tickers: sel, range });
    if (mine !== ticket || !$('#cmp-body')) return;
    // Keep the picked order so a ticker keeps its colour while others change
    const names = sel.filter((s) => r.series[s]);
    if (!names.length) { render('#cmp-body', failed(Object.assign(new Error('No price history came back for these tickers.'), { code: 'not_found' }), 'cmpRetry')); return; }
    const ends = names.map((n) => ({ n, v: r.series[n].filter(isNum).at(-1) }));
    render('#cmp-body', html`<div id="compare-chart" class="plot"></div>${dataTable('Show month ends as a table', ['Date', ...names], monthly(r.dates, ...names.map((n) => r.series[n])).map(([d, ...v]) => [d, ...v.map((x) => signedPct(x))]))}`);
    const dash = ['solid', 'dash', 'dot', 'dashdot'];
    plot('compare-chart', (c) => ({ data: names.map((n, i) => ({ x: r.dates, y: r.series[n], name: `${n} ${signedPct(ends[i].v)}`, type: 'scatter', mode: 'lines', connectgaps: true, line: { color: c.series[i], width: 2, dash: dash[i] }, hovertemplate: `${n} %{y:+.1f}%<extra></extra>` })), layout: { yaxis: { ticksuffix: '%', zeroline: true }, showlegend: true, margin: { l: 48, r: 12, t: 34, b: 30 }, annotations: [] } }), ends.map((e) => `${e.n} ${signedPct(e.v)}`).join(', '));
  } catch (e) { if (mine === ticket) render('#cmp-body', failed(e, 'cmpRetry')); }
}
on('change', { cmpPick: (el) => { if (el.checked && sel.length >= 4) { el.checked = false; toast('Four tickers at most. Untick one first.', 'error'); return; } sel = el.checked ? [...sel, el.value] : sel.filter((s) => s !== el.value); run(); } });
on('click', { cmpRange: (el) => { range = el.dataset.key; press(el); run(); }, cmpRetry: () => run() });
