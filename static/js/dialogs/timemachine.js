// What a signal said on a past date, and what happened next
import { api, seg } from '../core/api.js';
import { $, html, on, render } from '../core/dom.js';
import { S } from '../core/state.js';
import { count, daysAgo, isNum, longDate, move, pct, signedNum, signedPct, today, price } from '../core/format.js';
import { term } from '../core/glossary.js';
import { aiFill } from '../core/ai.js';
import { dialog, failed, loading, scoreScale, signalBadge } from '../core/ui.js';
import { reasonList, regimeTag } from '../views/signals.js';
import { hName } from '../views/scoreboard.js';

const fr = (v) => (isNum(v) ? move(v, signedPct(v * 100)) : '—');
let sym = null, asOf = null, ticket = 0;
export async function openTimeMachine(symbol) {
  sym = symbol;
  dialog('sb-drawer', { title: `${symbol}: signal history`, size: 'dlg-l', body: html`<div id="tm-body">${loading('Opening the history')}</div>` });
  try {
    const r = await api.get(`/api/scoreboard/${seg(symbol)}`);
    if (sym !== symbol || !$('#tm-body')) return;
    body(r.timeline || []);
  } catch (e) { render('#tm-body', failed(e)); }
}
function body(tl) {
  const first = tl[0]?.snapshot_date || '';
  render('#tm-body', html`<div class="chart-bar"><span class="lbl">Rewind to</span><div class="seg" role="group" aria-label="Rewind to">${[['1w', 7], ['1m', 30], ['3m', 90], ['6m', 180], ['1y', 365]].map(([l, n]) => html`<button type="button" data-click="tmGo" data-date="${daysAgo(n)}">${l} ago</button>`)}</div>
      <label class="sr" for="tm-date">Pick a date</label><input id="tm-date" type="date" max="${today()}" data-change="tmDate" style="width:auto"></div>
    <div id="tm-result" style="margin-top:18px"></div><p class="notice" style="margin-top:20px">One date is one example, and it is easy to pick a flattering one. The scoreboard measures all of them.</p>
    <section class="sec"><h3>Last ${Math.min(40, tl.length) || ''} recorded signals</h3>${tl.length ? html`<div class="scroll-x"><table class="tbl stack"><thead><tr><th scope="col">Date</th><th scope="col" class="l">Signal</th><th scope="col">Score</th><th scope="col">Price</th><th scope="col">1 month later</th><th scope="col" class="l">Source</th></tr></thead><tbody>${tl.slice(-40).reverse().map((t) => html`<tr><td class="l"><button type="button" class="link" data-click="tmGo" data-date="${t.snapshot_date}">${longDate(t.snapshot_date)}</button></td><td class="l" data-l="Signal">${signalBadge(t.signal)}</td><td data-l="Score">${isNum(t.confidence) ? Math.round(t.confidence) : '—'}</td><td data-l="Price">${price(t.price_close_adj)}</td><td data-l="1 month later">${t.matured_through < 20 ? html`<span class="muted">pending</span>` : fr(t.ret_20d)}</td><td class="l" data-l="Source">${t.source === 'live' ? 'Recorded live' : 'Replayed'}</td></tr>`)}</tbody></table></div>` : html`<p class="muted">Nothing recorded yet. Run a backfill on the scoreboard. You can still rewind above.</p>`}</section>`);
  const month = daysAgo(30);
  go(first && first > month ? tl[Math.floor(tl.length / 2)].snapshot_date : month);
}
async function go(date) {
  if (!date) return;
  asOf = date;
  const mine = ++ticket, at = sym;
  if ($('#tm-date')) $('#tm-date').value = date;
  render('#tm-result', loading(`Rebuilding ${sym} as it looked on ${longDate(date)}`, 2));
  try {
    const r = await api.get(`/api/timemachine/${seg(at)}?as_of=${seg(date)}`);
    if (mine === ticket && $('#tm-result')) draw(r);
  } catch (e) { if (mine === ticket) render('#tm-result', failed(e)); }
}
function draw(t) {
  const a = t.analysis, av = t.availability || {}, o = t.outcome || {}, d = t.price_disclosure || {};
  if (!a) { render('#tm-result', html`<p class="notice warn">${longDate(t.as_of)}: ${av.reason || 'there was not enough price history to rebuild the signal.'}</p>`); return; }
  render('#tm-result', html`<h3 style="font-size:1.33rem">On ${longDate(t.as_of)}</h3><p class="fine">Using only prices known by then. ${d.corporate_action ? html`${d.note} Adjusted ${price(d.adjusted)}, traded at ${price(d.as_traded)}.` : isNum(d.adjusted) ? `Price ${price(d.adjusted)}, adjusted for splits and dividends.` : ''}</p>
    <div class="two" style="margin-top:16px"><div><div class="row">${signalBadge(a.signal)} <span>${term('score')} <b class="num">${Math.round(a.confidence)}</b></span>${regimeTag(a.regime)}</div><div style="margin:14px 0 8px">${scoreScale(a.confidence)}</div><p class="fine">${term('adx')} ${a.regime?.adx ?? '—'}, ${term('atr')} ${isNum(a.regime?.atr_pct) ? pct(a.regime.atr_pct, 2) : '—'} of price, weighted sum ${signedNum(a.weighted_score, 3)}</p>
      ${reasonList(a.signals)}${a.suggested_stop ? html`<p class="stopline">${term('stop')} <b>${price(a.suggested_stop.price)}</b> <span class="muted">${a.suggested_stop.basis}</span></p>` : ''}
      ${av.unavailable?.length ? html`<div class="notice" style="margin-top:12px">Could not be worked out then:<ul class="bul">${av.unavailable.map((u) => html`<li>${u.signal}: ${u.reason}</li>`)}</ul></div>` : ''}</div>
    <div><h3>What happened next</h3><p style="margin:6px 0 12px">${o.verdict || o.note || 'No later prices are stored for this date.'}</p><table class="tbl"><thead><tr><th scope="col">After</th><th scope="col">Return</th><th scope="col">${term('nextopen', 'From next open')}</th><th scope="col">SPY</th></tr></thead><tbody>${[1, 5, 10, 20].map((h) => { const x = (o.horizons || {})[h] || {}; return html`<tr><td class="l">${hName(h)}</td>${x.matured ? html`<td>${fr(x.cc)}</td><td>${fr(x.no)}</td><td>${fr(x.spy_cc)}</td>` : html`<td colspan="3" class="muted">pending</td>`}</tr>`; })}</tbody></table>
      ${o.to_today ? html`<p class="fine" style="margin-top:10px">To today: ${fr(o.to_today.cc)} over ${count(o.to_today.days)} trading days.</p>` : ''}
      ${t.context?.length ? html`<p class="lbl" style="margin:16px 0 6px">Other dates, so this one is not cherry-picked</p><div class="row">${t.context.map((c) => html`<button type="button" class="tag" data-click="tmGo" data-date="${c.as_of}">${longDate(c.as_of)}: ${c.signal.toLowerCase()}, ${isNum(c.ret_20d) ? signedPct(c.ret_20d * 100) : 'pending'}</button>`)}</div>` : ''}
      ${S.aiEnabled ? html`<p style="margin-top:16px"><button type="button" class="btn" data-click="tmExplain">Explain what the signal saw</button></p><div id="tm-explain"></div>` : ''}</div></div><p class="disclaimer">${t.disclaimer || ''}</p>`);
}
on('click', {
  tmGo: (el) => { go(el.dataset.date); $('#sb-drawer .dlg-body').scrollTo({ top: 0 }); },
  tmExplain: (el) => aiFill('tm-explain', () => api.get(`/api/ai/timemachine-explain/${seg(sym)}?as_of=${seg(asOf)}${el.dataset.force === '1' ? '&force=1' : ''}`), 'tmExplain'),
});
on('change', { tmDate: (el) => go(el.value) });
