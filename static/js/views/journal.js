import { api, download } from '../core/api.js';
import { $, debounce, formValues, html, on, render } from '../core/dom.js';
import { S, cleanSymbol, listen, loadTrades } from '../core/state.js';
import { count, longDate, money, signedMoney, tone, price } from '../core/format.js';
import { aiBlock, aiWait } from '../core/ai.js';
import { confirmDialog, dataTable, empty, failed, icon, loading, signalBadge, toast } from '../core/ui.js';
import { plot } from '../core/charts.js';
import { openLogTrade } from '../dialogs/trade.js';

let filters = {};
export async function show(el) {
  render(el, html`<header class="page-head"><div><h1>Journal</h1><p>A record of every trade, so you can see how your decisions turned out.</p></div>
    <div class="row"><button type="button" class="btn btn-main" data-click="logTrade">Log trade</button><button type="button" class="btn" id="journal-ai-btn" data-click="journalReview" hidden>Review my trading</button><button type="button" class="btn" data-click="exportTrades">${icon('download', 16)} CSV</button></div></header>
    <div id="journal-ai"></div><div id="journal-chart"></div>
    <form class="controls" id="journal-filters" data-input="journalFilter" data-submit="journalFilter"><div class="field"><label for="journal-sym-filter">Ticker</label><input id="journal-sym-filter" name="symbol" class="sym-in" autocomplete="off" value="${filters.symbol || ''}"></div>
      <div class="field"><label for="journal-action-filter">Action</label><select id="journal-action-filter" name="action"><option value="">All</option>${['Buy', 'Sell', 'Short', 'Cover'].map((a) => html`<option ${filters.action === a ? 'selected' : ''}>${a}</option>`)}</select></div>
      <div class="field"><label for="journal-start">From</label><input id="journal-start" name="start" type="date" value="${filters.start || ''}"></div><div class="field"><label for="journal-end">To</label><input id="journal-end" name="end" type="date" value="${filters.end || ''}"></div></form>
    <div id="journal-content">${loading('Opening your journal')}</div>`);
  await reload();
}
let ticket = 0;
async function reload() {
  const mine = ++ticket;
  try { await loadTrades(filters); } catch (e) { if (mine === ticket) render('#journal-content', failed(e, 'journalRetry')); return; }
  if (mine === ticket && S.view === 'journal') draw();
}
function draw() {
  const any = Object.keys(filters).length > 0;
  $('#journal-ai-btn').hidden = !(S.aiEnabled && S.trades.length);
  if (!S.trades.length) {
    $('#journal-chart').replaceChildren();
    $('#journal-filters').hidden = !any;
    render('#journal-content', any ? empty('No trades match', 'Change or clear the filters to see more.', html`<button type="button" class="btn" data-click="journalClear">Clear filters</button>`)
      : empty('No trades logged', 'Log a trade when you make one, or start from a signal. Profit is worked out for you when you sell.', html`<button type="button" class="btn btn-main" data-click="logTrade">Log trade</button>`));
    return;
  }
  $('#journal-filters').hidden = false;
  drawChart();
  render('#journal-content', html`<div class="scroll-x"><table class="tbl stack journal-table"><thead><tr><th scope="col">Trade</th><th scope="col" class="l">Date</th><th scope="col">Shares</th><th scope="col">Price</th><th scope="col">Total</th><th scope="col">Profit</th><th scope="col" class="l">Signal</th><th scope="col" class="l">Notes</th><th scope="col"><span class="sr">Actions</span></th></tr></thead><tbody>${S.trades.map((t) => html`<tr>
    <td class="l start"><b>${t.action}</b> <span class="sym">${t.symbol}</span></td><td class="l" data-l="Date">${longDate(t.date)}</td><td data-l="Shares">${count(t.shares)}</td><td data-l="Price">${price(t.price)}</td><td data-l="Total">${money(t.total)}</td><td data-l="Profit" class="${tone(t.realized_pnl)}">${signedMoney(t.realized_pnl)}</td><td class="l ${t.signal_triggered ? '' : 'none'}" data-l="Signal">${t.signal_triggered ? (t.signal_type ? signalBadge(t.signal_type) : html`<span class="tag">From a signal</span>`) : ''}</td><td class="l ${t.notes ? 'full' : 'none'}" data-l="Notes">${t.notes || ''}</td><td class="acts full"><button type="button" class="btn-icon" data-click="deleteTrade" data-id="${t.id}" aria-label="Delete ${t.action} ${t.symbol} from ${longDate(t.date)}">${icon('close', 17)}</button></td></tr>`)}</tbody></table></div>`);
}
function drawChart() {
  const closed = S.trades.filter((t) => ['Sell', 'Cover'].includes(t.action) && t.realized_pnl != null).sort((a, b) => a.date.localeCompare(b.date) || a.id - b.id);
  if (closed.length < 2) { render('#journal-chart', html`<p class="notice">A running profit chart appears once two closed trades have a profit recorded.</p>`); return; }
  let run = 0;
  const y = closed.map((t) => Math.round((run += t.realized_pnl) * 100) / 100);
  const wins = closed.filter((t) => t.realized_pnl > 0).length;
  render('#journal-chart', html`<section><div class="sec-head"><h2>Closed trades: <span class="num ${tone(run)}">${signedMoney(run)}</span></h2><p>${wins} of ${closed.length} made money</p></div><div id="pnl-chart" class="plot plot-s"></div>${dataTable('Show as a table', ['Date', 'Trade', 'Profit', 'Running total'], closed.map((t, i) => [t.date, `${t.action} ${t.symbol}`, signedMoney(t.realized_pnl), signedMoney(y[i])]))}<div style="height:24px"></div></section>`);
  plot('pnl-chart', (c) => ({ data: [{ x: closed.map((t) => t.date), y, type: 'scatter', mode: 'lines+markers', line: { color: c.accent, width: 2, shape: 'hv' }, marker: { size: 8, color: c.surface, line: { color: c.accent, width: 2 } }, text: closed.map((t) => `${t.action} ${t.symbol}: ${signedMoney(t.realized_pnl)}`), hovertemplate: '%{text}<br>Total %{y:$,.2f}<extra></extra>' }],
    layout: { yaxis: { tickprefix: '$', zeroline: true, zerolinewidth: 1 }, xaxis: { type: 'date' }, showlegend: false, hovermode: 'closest', margin: { l: 58, r: 14, t: 10, b: 30 } } }), `Running profit over ${closed.length} closed trades, ending at ${signedMoney(run)}`);
}
const applyFilters = debounce((form) => {
  const v = formValues(form);
  v.symbol = cleanSymbol(v.symbol);
  filters = Object.fromEntries(Object.entries(v).filter(([, x]) => x));
  reload();
}, 275);
async function review(force) {
  render('#journal-ai', aiWait('Claude is reading your trades'));
  try {
    const r = await api.post('/api/ai/journal-review', { force: !!force });
    if (!r.enabled) { $('#journal-ai').replaceChildren(); return; }
    const o = r.result?.observations || [];
    render('#journal-ai', r.message ? html`<p class="notice">${r.message}</p>` : o.length ? aiBlock(html`<h3>Patterns to consider</h3><ul class="bul">${o.map((x) => html`<li>${x}</li>`)}</ul><p class="fine">${r.result.disclaimer}</p>`, 'journalReview') : html`<p class="notice">No clear patterns yet.</p>`);
  } catch (e) { render('#journal-ai', html`<p class="notice">Claude could not be reached. ${e.message}</p>`); }
}
on('input', { journalFilter: (form) => applyFilters(form) });
on('submit', { journalFilter: (form) => applyFilters(form) });
on('click', {
  logTrade: () => openLogTrade(), journalRetry: () => reload(), journalReview: (el) => review(el.dataset.force === '1'),
  journalClear: () => { filters = {}; show($('#view-journal')); },
  exportTrades: () => download('/api/trades/export/csv', 'trades.csv').catch((e) => toast(e.message, 'error')),
  deleteTrade: async (el) => {
    const t = S.trades.find((x) => x.id === Number(el.dataset.id));
    if (!t || !await confirmDialog(`Delete this trade: ${t.action} ${count(t.shares)} ${t.symbol} on ${longDate(t.date)}? It cannot be brought back.`, { title: 'Delete trade', confirmText: 'Delete' })) return;
    try { await api.del(`/api/trades/${t.id}`); toast('Trade deleted.'); await reload(); } catch (e) { toast(e.message, 'error'); }
  },
});
listen('trades', () => { if (S.view === 'journal') reload(); });
