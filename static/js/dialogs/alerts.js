import { api } from '../core/api.js';
import { $, html, on, render } from '../core/dom.js';
import { S } from '../core/state.js';
import { ago, plural, price } from '../core/format.js';
import { busy, dialog, toast } from '../core/ui.js';
import { notify, paintBell, pollAlerts } from '../refresh.js';

const at = (s) => { const t = Date.parse(/[zZ]|[+-]\d\d:?\d\d$/.test(s) ? s : `${s}Z`); return Number.isNaN(t) ? '' : ago(t); };
async function open() {
  await pollAlerts();
  const list = S.alertEvents, active = S.watchlist.filter((t) => t.alert_price);
  dialog('alerts-dialog', { title: 'Alerts', size: 'dlg-s dlg-full', body: html`
    <section><h3>New since you last looked</h3>${list.length ? html`<ul>${list.map((e) => html`<li class="setrow"><div><b>${e.symbol}</b> went ${e.direction} ${price(e.threshold)}<p>It was ${price(e.price)}, ${at(e.created_at)}</p></div><button type="button" class="btn btn-s" data-click="chart" data-sym="${e.symbol}">Chart</button></li>`)}</ul>` : html`<p class="muted" style="margin-top:6px">Nothing new.</p>`}</section>
    <section class="sec"><h3>Watching</h3><p style="margin:6px 0 12px">${active.length ? html`${plural(active.length, 'price alert')}: ${active.map((t) => `${t.symbol} ${t.alert_direction} ${price(t.alert_price)}`).join(', ')}.` : 'No price alerts are set.'}</p><div class="row"><button type="button" class="btn" data-click="openSettings" data-tab="alerts">Set alerts</button><button type="button" class="btn" data-click="checkAlerts">Check now</button></div></section>
    <section class="sec" id="notif-box"></section>` });
  drawNotif();
  if (list.length) {
    try { await api.post('/api/alerts/events/seen'); S.alertEvents = []; paintBell(); } catch { /* badge stays until it works */ }
  }
}
function drawNotif() {
  const p = 'Notification' in window ? Notification.permission : 'none';
  render('#notif-box', html`<h3>Notifications on this device</h3>${p === 'granted' ? html`<p class="muted" style="margin-top:6px">On. They appear while this page is open. For alerts at other times, add a webhook in Settings.</p>` : p === 'default' ? html`<p style="margin:6px 0 12px">Get a pop-up when a price crosses your line.</p><button type="button" class="btn btn-main" data-click="askNotif">Turn on notifications</button>` : html`<p class="muted" style="margin-top:6px">${p === 'denied' ? 'Blocked in your browser. Allow notifications for this site in the browser settings, then come back.' : 'This browser does not support them here. A secure (https) address may be needed.'}</p>`}`);
}
on('click', {
  openAlerts: () => open(),
  askNotif: async () => { if (await Notification.requestPermission() === 'granted') notify('PG Stock Analysis', 'Price alerts are on.'); if ($('#notif-box')) drawNotif(); },
  checkAlerts: (el) => busy(el, 'Checking', async () => {
    try { const r = await api.post('/api/alerts/check'); const n = Array.isArray(r.fired) ? r.fired.length : Number(r.fired) || 0; toast(n ? `${plural(n, 'alert')} fired.` : 'No price has crossed its line.'); if (n) open(); } catch (e) { toast(e.message, 'error'); }
  }),
});
