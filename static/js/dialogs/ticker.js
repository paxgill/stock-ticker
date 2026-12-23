import { api, seg } from '../core/api.js';
import { $, formValues, html, on } from '../core/dom.js';
import { S, emit, find } from '../core/state.js';
import { busy, closeDialog, dialog, toast } from '../core/ui.js';

export const TIERS = ['Core Hold', 'Active Watch', 'Speculative'];
export function openTicker(sym) {
  const t = find(sym);
  if (!t) return;
  dialog('ticker-dialog', { title: `${sym} details`, size: 'dlg-s dlg-full', body: html`<form class="form" data-submit="saveTicker" data-sym="${sym}">
    <fieldset class="pills"><legend>Tier</legend>${TIERS.map((x) => html`<label class="pill"><input type="radio" name="tier" value="${x}" ${t.tier === x ? 'checked' : ''}>${x}</label>`)}</fieldset>
    <div class="field"><label for="td-tags">Tags, separated by commas</label><input id="td-tags" name="tags" value="${(t.tags || []).join(', ')}" placeholder="core, tech, long-term" autocomplete="off"></div>
    <fieldset class="fields" style="border:0;padding:0"><legend class="lbl" style="margin-bottom:6px">Price alert</legend><div class="field"><label class="sr" for="td-dir">Direction</label><select id="td-dir" name="alert_direction"><option value="">No alert</option><option value="above" ${t.alert_direction === 'above' ? 'selected' : ''}>Goes above</option><option value="below" ${t.alert_direction === 'below' ? 'selected' : ''}>Goes below</option></select></div><div class="field"><label class="sr" for="td-price">Alert price</label><input id="td-price" name="alert_price" type="number" step="any" min="0" placeholder="Price" value="${t.alert_price ?? ''}"></div></fieldset>
    <div class="field"><label for="td-notes">Notes</label><textarea id="td-notes" name="notes" rows="3" placeholder="Why are you watching it?">${t.notes || ''}</textarea></div><p class="field-error" role="alert"></p>
    <div class="dlg-foot"><button type="button" class="btn" data-click="closeDialog">Cancel</button><button class="btn btn-main">Save details</button></div></form>` });
}
on('submit', {
  saveTicker: (form) => busy($('.btn-main', form), 'Saving', async () => {
    const v = formValues(form), sym = form.dataset.sym;
    const hasAlert = v.alert_direction && v.alert_price > 0;
    if (v.alert_direction && !hasAlert) { $('.field-error', form).textContent = 'Enter a price for the alert, or choose No alert.'; return; }
    const body = { tier: v.tier || 'Active Watch', notes: v.notes, tags: [...new Set(v.tags.split(',').map((s) => s.trim()).filter(Boolean))], alert_direction: hasAlert ? v.alert_direction : null, alert_price: hasAlert ? v.alert_price : null };
    try {
      const saved = await api.put(`/api/watchlist/${seg(sym)}`, body);
      Object.assign(find(sym) || {}, body, saved?.symbol ? saved : {});
      S.triggered.delete(sym);
      closeDialog('ticker-dialog');
      emit('watchlist');
      toast('Details saved.', 'ok');
    } catch (e) { $('.field-error', form).textContent = e.message; }
  }),
});
