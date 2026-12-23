// How many shares to trade so that hitting the stop costs a set share of your account
import { api } from '../core/api.js';
import { $, debounce, formValues, html, on, render } from '../core/dom.js';
import { S, cleanSymbol, store } from '../core/state.js';
import { count, money, pct, price, priceInput } from '../core/format.js';
import { term } from '../core/glossary.js';
import { dialog, warnings } from '../core/ui.js';
import { openLogTrade } from './trade.js';

let result = null;
export function openSizing({ symbol = '', entry = null, stop = null } = {}) {
  const saved = store.get('pg_sizing', {}) || {};
  const total = S.portfolio.reduce((a, p) => a + (S.quotes[p.symbol]?.price || p.cost_basis || 0) * p.shares, 0);
  result = null;
  dialog('sizing-dialog', { title: 'Position size', size: 'dlg-full', body: html`<p>Works out how many shares to trade so that being wrong costs only what you decided in advance.</p>
    <form class="form" data-input="sizing" data-submit="sizing" id="sizing-form"><div class="fields">
      <div class="field"><label for="sz-symbol">Ticker (optional)</label><input id="sz-symbol" name="symbol" class="sym-in" value="${symbol}" autocomplete="off" maxlength="16" data-change="sizingSymbol"></div>
      <div class="field"><label for="sz-entry">Entry price</label><input id="sz-entry" name="entry" type="number" step="any" min="0" value="${priceInput(entry)}"></div>
      <div class="field"><label for="sz-stop">${term('stop', 'Stop price')}</label><input id="sz-stop" name="stop" type="number" step="any" min="0" value="${priceInput(stop)}"></div>
      <div class="field"><label for="sz-equity">Account size, $</label><input id="sz-equity" name="equity" type="number" step="any" min="0" value="${saved.equity ?? (total ? Math.round(total) : 10000)}"></div>
      <div class="field"><label for="sz-risk">Most you will lose, % of account</label><input id="sz-risk" name="risk_pct" type="number" step="any" min="0" max="100" value="${saved.risk_pct ?? 1}"></div>
      <div class="field"><label for="sz-max">Largest position, % of account</label><input id="sz-max" name="max_position_pct" type="number" step="any" min="0" max="100" value="${saved.max_position_pct ?? 20}"></div></div></form>
    <div id="sizing-result" aria-live="polite"></div>` });
  calc();
}
let ticket = 0;
async function calc() {
  const form = $('#sizing-form');
  if (!form) return;
  const v = formValues(form), mine = ++ticket;
  if (![v.entry, v.stop, v.equity, v.risk_pct, v.max_position_pct].every((x) => x > 0)) { render('#sizing-result', html`<p class="notice">Fill in the entry price and the stop to see a size.</p>`); return; }
  store.set('pg_sizing', { equity: v.equity, risk_pct: v.risk_pct, max_position_pct: v.max_position_pct });
  try {
    const r = await api.post('/api/position-size', { ...v, symbol: cleanSymbol(v.symbol) || undefined });
    if (mine !== ticket || !$('#sizing-result')) return;
    result = { ...r, symbol: cleanSymbol(v.symbol), entry: v.entry, stop: v.stop };
    render('#sizing-result', html`<div class="result" id="sizing-shares">${count(r.shares)} ${r.shares === 1 ? 'share' : 'shares'}<small>${money(r.position_value)} in total, ${pct((r.position_value / v.equity) * 100, 0)} of your account</small></div>
      <p style="margin-top:12px">${r.shares > 0 ? html`${v.stop > v.entry ? 'The stop is above the entry, so this is a short: you gain if the price falls. ' : ''}If it ${v.stop > v.entry ? 'rises' : 'falls'} to ${price(v.stop)} you lose about <b>${money(r.risk_amount)}</b>, or ${price(r.risk_per_share)} a share. ${r.capped_by === 'max_position' ? 'The largest-position limit is what holds this back, not the risk.' : ''}` : 'Your limits leave no room for a single share. Use a closer stop, a cheaper stock or a larger limit.'}</p>${r.warnings?.length ? warnings(r.warnings) : html`<p class="fine" style="margin-top:12px">A stop is not a guarantee. If the price jumps overnight you can lose more than this.</p>`}${r.shares > 0 && result.symbol ? html`<p style="margin-top:14px"><button type="button" class="btn" data-click="sizingLog">Log this trade</button></p>` : ''}`);
  } catch (e) { if (mine === ticket) render('#sizing-result', html`<p class="notice bad">${e.message}</p>`); }
}
const soon = debounce(calc, 250);
on('input', { sizing: soon });
on('submit', { sizing: () => calc() });
on('change', { sizingSymbol: (el) => { const q = S.quotes[cleanSymbol(el.value)], e = $('#sz-entry'); if (q?.price && !e.value) { e.value = priceInput(q.price); calc(); } } });
on('click', { sizingLog: () => openLogTrade({ symbol: result.symbol, action: result.stop > result.entry ? 'Short' : 'Buy', price: result.entry, shares: result.shares, notes: `Planned stop ${price(result.stop)}` }) });
