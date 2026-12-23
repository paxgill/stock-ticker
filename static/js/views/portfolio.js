import { api, download } from '../core/api.js';
import { $, formValues, html, on, render } from '../core/dom.js';
import { S, cleanSymbol, listen, loadPortfolio } from '../core/state.js';
import { count, dec, isNum, longDate, money, pct, plural, signedMoney, signedPct, today, tone, price } from '../core/format.js';
import { term } from '../core/glossary.js';
import { busy, closeDialog, confirmDialog, dialog, empty, failed, icon, loading, toast, warnings } from '../core/ui.js';
import { refreshQuotes } from '../refresh.js';
import { openImport } from '../dialogs/import.js';
import { openSizing } from '../dialogs/sizing.js';

export async function show(el) {
  render(el, html`<header class="page-head"><div><h1>Portfolio</h1><p>What you hold, what it is worth and how much risk it carries.</p></div>
    <div class="row"><button type="button" class="btn btn-main" data-click="addPosition">Add position</button><button type="button" class="btn" data-click="openSizing">Position size</button><button type="button" class="btn" data-click="importPortfolio">Import CSV</button><button type="button" class="btn" data-click="exportPortfolio">Export CSV</button></div></header>
    <div id="portfolio-summary"></div><div id="portfolio-content">${loading('Opening your portfolio')}</div><div id="portfolio-risk"></div>`);
  await reload();
}
async function reload() {
  try { await loadPortfolio(); } catch (e) { render('#portfolio-content', failed(e, 'portfolioRetry')); return; }
  if (S.view !== 'portfolio') return;
  draw();
  const missing = S.portfolio.some((p) => !S.quotes[p.symbol]);
  if (missing) refreshQuotes({ quiet: true });
  loadRisk();
}

let ticket = 0;
async function draw() {
  if (!$('#portfolio-content')) return;
  if (!S.portfolio.length) {
    $('#portfolio-summary').replaceChildren();
    render('#portfolio-content', empty('No positions yet', 'Add what you own to see its value, your gain and the risk you are carrying.', html`<button type="button" class="btn btn-main" data-click="addPosition">Add position</button><button type="button" class="btn" data-click="importPortfolio">Import from CSV</button>`));
    return;
  }
  render('#portfolio-content', html`<div class="scroll-x"><table class="tbl stack portfolio-table"><thead><tr><th scope="col">Ticker</th><th scope="col">Shares</th><th scope="col">${term('costbasis', 'Paid')}</th><th scope="col">Price</th><th scope="col">Value</th><th scope="col">Gain or loss</th><th scope="col">Today</th><th scope="col" class="l">Notes</th><th scope="col"><span class="sr">Actions</span></th></tr></thead>
    <tbody>${S.portfolio.map((p) => {
      const q = S.quotes[p.symbol], ok = q && !q.error && isNum(q.price), cur = q?.currency;
      const value = ok ? p.shares * q.price : null, gain = ok ? value - p.shares * p.cost_basis : null;
      const gp = ok && p.cost_basis ? (q.price / p.cost_basis - 1) * 100 : null, day = ok ? p.shares * q.change : null;
      return html`<tr><td class="l"><button type="button" class="sym-btn" data-click="chart" data-sym="${p.symbol}">${p.symbol}</button><small>${p.date_acquired ? `since ${longDate(p.date_acquired)}` : ''}</small></td><td data-l="Shares">${count(p.shares)}</td><td data-l="Paid">${price(p.cost_basis, cur)}</td><td data-l="Price">${ok ? html`<span class="live ${q.stale ? 'stale' : ''}" data-pulse="${p.symbol}">${price(q.price, cur)}</span>` : html`<span class="muted">no price</span>`}</td><td data-l="Value">${money(value, 2, cur)}</td><td data-l="Gain" class="${tone(gain)}">${signedMoney(gain, 2, cur)} <small class="${tone(gain)}">${signedPct(gp)}</small></td><td data-l="Today" class="${tone(day)}">${signedMoney(day, 2, cur)}</td><td class="l ${p.notes ? 'full' : 'none'}" data-l="Notes">${p.notes || ''}</td>
        <td class="acts full"><button type="button" class="btn-icon" data-click="editPosition" data-id="${p.id}" aria-label="Edit ${p.symbol} position">${icon('edit', 17)}</button><button type="button" class="btn-icon" data-click="deletePosition" data-id="${p.id}" aria-label="Delete ${p.symbol} position">${icon('close', 17)}</button></td></tr>`;
    })}</tbody></table></div>`);
  const mine = ++ticket;
  try {
    const s = await api.post('/api/portfolio/summary', { quotes: S.quotes });
    if (mine !== ticket || S.view !== 'portfolio' || !S.portfolio.length) return;
    const b = s.best_performer, w = s.worst_performer;
    render('#portfolio-summary', html`<dl class="stats"><div><dt>Value</dt><dd><span class="live">${money(s.total_value)}</span></dd></div><div><dt>Invested</dt><dd>${money(s.total_invested)}</dd></div>
      <div><dt>Total return</dt><dd class="${tone(s.total_pnl)}">${signedMoney(s.total_pnl)}<small>${signedPct(s.total_pnl_pct, 2)}</small></dd></div><div><dt>Today</dt><dd class="${tone(s.day_gain)}">${signedMoney(s.day_gain)}</dd></div>
      ${b ? html`<div><dt>Best</dt><dd class="words">${b.symbol}<small class="num ${tone(b.pnl_pct)}">${signedPct(b.pnl_pct)}</small></dd></div>` : ''}${w && w.symbol !== b?.symbol ? html`<div><dt>Worst</dt><dd class="words">${w.symbol}<small class="num ${tone(w.pnl_pct)}">${signedPct(w.pnl_pct)}</small></dd></div>` : ''}</dl>${s.converted?.length || s.unconverted?.length ? html`<p class="fine" style="margin-top:8px">${s.converted?.length ? `Totals are in dollars at today\u2019s exchange rate (${s.converted.join(', ')}). ` : ''}${s.unconverted?.length ? `No exchange rate for ${s.unconverted.join(', ')}, so the totals are off.` : ''}</p>` : ''}<div style="height:24px"></div>`);
  } catch { $('#portfolio-summary')?.replaceChildren(); }
}

// Risk panel
let riskTicket = 0;
async function loadRisk() {
  if (!S.portfolio.length) { riskTicket++; $('#portfolio-risk')?.replaceChildren(); return; }
  const mine = ++riskTicket;
  render('#portfolio-risk', html`<section class="sec"><h2>Risk</h2>${loading('Measuring a year of daily moves', 2)}</section>`);
  try {
    const r = await api.get('/api/portfolio/risk');
    if (mine !== riskTicket || S.view !== 'portfolio') return;
    if (r.insufficient) { render('#portfolio-risk', html`<section class="sec"><h2>Risk</h2>${empty('Not enough history yet', (r.warnings || []).join(' ') || 'Risk needs a few months of shared price history for your holdings.')}</section>`); return; }
    drawRisk(r);
  } catch (e) { if (mine === riskTicket && S.view === 'portfolio') render('#portfolio-risk', html`<section class="sec"><h2>Risk</h2>${failed(e, 'riskRetry')}</section>`); }
}
function drawRisk(r) {
  const pos = [...(r.positions || [])].sort((a, b) => (b.risk_share ?? 0) - (a.risk_share ?? 0));
  const top = Math.max(...pos.flatMap((p) => [Math.abs(p.weight || 0), Math.abs(p.risk_share || 0)]), 1);
  const lead = pos[0];
  const n = pos.length;
  render('#portfolio-risk', html`<section class="sec"><div class="sec-head"><h2>Risk</h2><p>From ${plural(r.observations, 'trading day')} of history. The next year can be rougher.</p></div>
    <p class="verdict">${n > 1 && isNum(r.effective_holdings) ? html`Your ${n} holdings are spread like ${dec(r.effective_holdings, 1)} equal ones. ` : ''}${n > 1 && lead && isNum(lead.risk_share) ? html`${lead.symbol} causes ${pct(lead.risk_share, 0)} of the ups and downs with ${pct(lead.weight, 0)} of the money.` : ''}</p>
    ${warnings([...(r.warnings || []), ...(r.missing?.length ? [`Left out because no prices came back: ${r.missing.join(', ')}.`] : [])])}
    <dl class="stats"><div><dt>${term('var')}</dt><dd>${money(isNum(r.var_95_1d) ? Math.abs(r.var_95_1d) : null, 0)}<small class="muted">1 day in 20, or worse</small></dd></div><div><dt>${term('beta')}</dt><dd>${dec(r.beta)}</dd></div><div><dt>${term('volatility')}</dt><dd>${pct(r.volatility)}<small class="muted">a year</small></dd></div><div><dt>${term('drawdown', 'Worst drop, 1 year')}</dt><dd>${pct(isNum(r.drawdown_1y) ? -Math.abs(r.drawdown_1y) : null)}</dd></div><div><dt>${term('effective')}</dt><dd>${dec(r.effective_holdings, 1)}<small class="muted">largest is ${pct(r.top_weight, 0)}</small></dd></div><div><dt>${term('correlation', 'Average correlation')}</dt><dd>${dec(r.correlation_avg)}</dd></div></dl>
    <div class="two" style="margin-top:24px"><div><h3 style="margin-bottom:6px">Money against ${term('riskshare')}</h3><p class="fine"><i class="key"></i>Share of the money&ensp;<i class="key key-2"></i>Share of the risk</p>
      <table class="tbl"><thead><tr><th scope="col">Ticker</th><th scope="col"></th><th scope="col">Money</th><th scope="col">Risk</th><th scope="col">${term('beta')}</th></tr></thead><tbody>${pos.map((p) => html`<tr><td class="sym">${p.symbol}</td><td><div class="bars" aria-hidden="true"><i style="width:${(Math.abs(p.weight || 0) / top) * 100}%"></i><i style="width:${(Math.abs(p.risk_share || 0) / top) * 100}%"></i></div></td><td>${pct(p.weight, 0)}</td><td>${pct(p.risk_share, 0)}</td><td>${dec(p.beta)}</td></tr>`)}</tbody></table></div>
    ${r.sector_weights?.length ? html`<div><h3 style="margin-bottom:6px">By sector</h3><p class="fine">Holdings in one sector tend to fall together.</p><table class="tbl"><thead><tr><th scope="col">Sector</th><th scope="col"></th><th scope="col">Money</th></tr></thead><tbody>${r.sector_weights.map((s) => html`<tr><td class="l">${s.sector || 'Unknown'}</td><td><div class="bars" aria-hidden="true"><i style="width:${s.weight}%"></i></div></td><td>${pct(s.weight, 0)}</td></tr>`)}</tbody></table></div>` : ''}</div></section>`);
}

function edit(p) {
  dialog('position-dialog', { title: p ? `Edit ${p.symbol}` : 'Add position', body: html`<form class="form" data-submit="savePosition" data-id="${p?.id ?? ''}">
    <div class="fields"><div class="field"><label for="pos-symbol">Ticker</label><input id="pos-symbol" name="symbol" class="sym-in" value="${p?.symbol || ''}" required maxlength="16" autocapitalize="characters" autocomplete="off" ${p ? '' : 'autofocus'}></div><div class="field"><label for="pos-shares">Shares</label><input id="pos-shares" name="shares" type="number" step="any" min="0" required value="${p?.shares ?? ''}"></div>
    <div class="field"><label for="pos-cost">Price paid per share</label><input id="pos-cost" name="cost_basis" type="number" step="any" min="0" required value="${p?.cost_basis ?? ''}"></div><div class="field"><label for="pos-date">Date bought</label><input id="pos-date" name="date_acquired" type="date" max="${today()}" value="${p ? p.date_acquired || '' : today()}"></div></div>
    <div class="field"><label for="pos-notes">Notes</label><textarea id="pos-notes" name="notes" rows="2">${p?.notes || ''}</textarea></div><p class="field-error" role="alert"></p>
    <div class="dlg-foot"><button type="button" class="btn" data-click="closeDialog">Cancel</button><button class="btn btn-main">Save position</button></div></form>` });
}
on('submit', {
  savePosition: (form) => {
    const v = formValues(form), err = $('.field-error', form);
    v.symbol = cleanSymbol(v.symbol);
    if (!v.symbol) { err.textContent = 'Enter a ticker.'; return; }
    if (!(v.shares > 0)) { err.textContent = 'Shares must be more than zero.'; return; }
    if (!(v.cost_basis >= 0)) { err.textContent = 'Enter the price you paid.'; return; }
    v.date_acquired ||= null;
    busy(form.querySelector('.btn-main'), 'Saving', async () => {
      try {
        if (form.dataset.id) await api.put(`/api/portfolio/${form.dataset.id}`, v); else await api.post('/api/portfolio', v);
        closeDialog('position-dialog');
        toast('Position saved.', 'ok');
        await reload();
      } catch (e) { err.textContent = e.message; }
    });
  },
});
on('click', {
  addPosition: () => edit(null),
  editPosition: (el) => edit(S.portfolio.find((p) => p.id === Number(el.dataset.id))),
  deletePosition: async (el) => {
    const p = S.portfolio.find((x) => x.id === Number(el.dataset.id));
    if (!p || !await confirmDialog(`Remove ${count(p.shares)} shares of ${p.symbol} from your portfolio? Your journal is not changed.`, { title: 'Remove position', confirmText: 'Remove' })) return;
    try { await api.del(`/api/portfolio/${p.id}`); toast('Position removed.'); await reload(); } catch (e) { toast(e.message, 'error'); }
  },
  importPortfolio: () => openImport('portfolio'),
  exportPortfolio: () => download('/api/portfolio/export/csv', 'portfolio.csv').catch((e) => toast(e.message, 'error')),
  portfolioRetry: () => reload(), riskRetry: () => loadRisk(),
  openSizing: () => openSizing(),
});
listen('quotes', () => { if (S.view === 'portfolio') draw(); });
listen('portfolio', () => { if (S.view === 'portfolio') reload(); });
