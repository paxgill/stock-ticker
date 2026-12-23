import { api } from '../core/api.js';
import { $, debounce, formValues, html, on } from '../core/dom.js';
import { cleanSymbol, emit } from '../core/state.js';
import { isNum, money, today, priceInput } from '../core/format.js';
import { term } from '../core/glossary.js';
import { busy, closeDialog, dialog, toast } from '../core/ui.js';

const closing = (a) => a === 'Sell' || a === 'Cover';
let origin = {};
export function openLogTrade(o = {}) {
  origin = { signal: o.signal || null, confidence: o.confidence ?? null };
  dialog('trade-dialog', { title: 'Log trade', size: 'dlg-full', body: html`<form class="form" data-submit="saveTrade" data-input="tradeEdit" id="trade-form">
    <fieldset class="pills"><legend>What you did</legend>${['Buy', 'Sell', 'Short', 'Cover'].map((a) => html`<label class="pill"><input type="radio" name="action" value="${a}" ${(o.action || 'Buy') === a ? 'checked' : ''}>${a}</label>`)}</fieldset>
    <div class="fields"><div class="field"><label for="trade-symbol">Ticker</label><input id="trade-symbol" name="symbol" class="sym-in" required maxlength="16" autocomplete="off" value="${o.symbol || ''}" ${o.symbol ? '' : 'autofocus'}></div><div class="field"><label for="trade-shares">Shares</label><input id="trade-shares" name="shares" type="number" step="any" min="0" required value="${o.shares ?? ''}" ${o.symbol && !o.shares ? 'autofocus' : ''}></div><div class="field"><label for="trade-price">Price per share</label><input id="trade-price" name="price" type="number" step="any" min="0" required value="${priceInput(o.price)}"></div><div class="field"><label for="trade-date">Date</label><input id="trade-date" name="date" type="date" required max="${today()}" value="${today()}"></div></div>
    <div class="field" id="pnl-field" ${closing(o.action) ? '' : 'hidden'}><label for="trade-pnl">Profit or loss on this trade</label><input id="trade-pnl" name="realized_pnl" type="number" step="any" style="max-width:200px"><p class="fine" id="pnl-note">Filled in from your earlier trades, ${term('fifo', 'first in, first out')}. You can change it.</p></div>
    <div class="field"><label for="trade-notes">Notes</label><textarea id="trade-notes" name="notes" rows="2" placeholder="Why did you make this trade?">${o.notes || ''}</textarea></div>
    <label class="check"><input type="checkbox" id="trade-signal-cb" name="signal_triggered" ${o.signal ? 'checked' : ''}><span>A signal from this app prompted it</span></label><p class="field-error" role="alert"></p>
    <div class="dlg-foot"><button type="button" class="btn" data-click="closeDialog">Cancel</button><button class="btn btn-main">Log trade</button></div></form>` });
  if (closing(o.action)) prefill();
}
let ticket = 0;
const prefill = debounce(async () => {
  const form = $('#trade-form');
  if (!form) return;
  const v = formValues(form), box = $('#trade-pnl'), mine = ++ticket;
  if (!closing(v.action) || box.dataset.typed === '1' || !v.symbol || !(v.shares > 0) || !(v.price > 0)) return;
  try {
    const r = await api.post('/api/portfolio/fifo-preview', { symbol: cleanSymbol(v.symbol), shares: v.shares, price: v.price, action: v.action, date: v.date });
    if (mine !== ticket || !$('#trade-pnl') || box.dataset.typed === '1' || !closing(formValues(form).action)) return;
    if (r?.realized_pnl != null) box.value = r.realized_pnl;
    $('#pnl-note').textContent = r.sufficient_lots === false ? 'Your journal has fewer open shares than this, so check the number.' : isNum(r.blended_cost) ? `Worked out from your earlier trades, oldest first. Average cost ${money(r.blended_cost)}.` : 'Worked out from your earlier trades, oldest first.';
  } catch { /* the user can type it */ }
}, 250);
on('input', {
  tradeEdit: (form, e) => {
    if (e.target.id === 'trade-pnl') { e.target.dataset.typed = e.target.value === '' ? '' : '1'; return; }
    const v = formValues(form), show = closing(v.action), box = $('#trade-pnl');
    $('#pnl-field').hidden = !show;
    // A buy has no profit, so do not carry one over from Sell
    if (!show) { box.value = ''; box.dataset.typed = ''; }
    prefill();
  },
});
on('submit', {
  saveTrade: (form) => busy($('.btn-main', form), 'Saving', async () => {
    const v = formValues(form), err = $('.field-error', form);
    v.symbol = cleanSymbol(v.symbol);
    if (!v.symbol || !(v.shares > 0) || !(v.price > 0)) { err.textContent = 'Fill in the ticker, shares and price. They must be more than zero.'; return; }
    if (!closing(v.action)) v.realized_pnl = null;
    v.signal_type = v.signal_triggered ? origin.signal : null;
    v.signal_confidence = v.signal_triggered && origin.signal ? origin.confidence : null;
    try {
      await api.post('/api/trades', v);
      closeDialog('trade-dialog');
      closeDialog('sizing-dialog');
      emit('trades');
      toast('Trade logged.', 'ok');
    } catch (e) { err.textContent = e.message; }
  }),
});
