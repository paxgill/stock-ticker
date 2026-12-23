import { api } from '../core/api.js';
import { html, on, render } from '../core/dom.js';
import { S, listen, validSymbol } from '../core/state.js';
import { dec, isNum } from '../core/format.js';
import { term } from '../core/glossary.js';
import { empty, failed, icon, loading } from '../core/ui.js';

let data = null, forList = '';
const key = () => S.watchlist.map((t) => t.symbol).join();
export function show(el) {
  render(el, html`<header class="page-head"><div><h1>Correlation</h1><p>Which of your stocks have their good and bad days together. If they all do, owning several of them spreads less risk than it seems.</p></div>
    <div class="row"><button type="button" class="btn" data-click="corrRefresh">${icon('refresh', 16)} Refresh</button></div></header><div id="corr-plot"></div>`);
  if (S.watchlist.length < 2) { render('#corr-plot', empty('Two tickers are needed', 'Add at least two tickers to your watchlist to compare them.')); return; }
  if (data && forList === key()) draw(); else load();
}
async function load() {
  const k = key();
  render('#corr-plot', loading('Comparing daily moves'));
  try {
    const r = await api.post('/api/correlation', { tickers: S.watchlist.map((t) => t.symbol).filter(validSymbol) });
    if (!r.tickers?.length) throw Object.assign(new Error('No price history came back. Yahoo may be limiting requests.'), { code: 'provider_down' });
    data = r; forList = k;
    if (S.view === 'correlation') draw();
  } catch (e) { render('#corr-plot', failed(e, 'corrRefresh')); }
}
const cell = (v) => `background:color-mix(in srgb, var(${v >= 0 ? '--pos-end' : '--neg-end'}) ${Math.round(Math.abs(v) * 100)}%, var(--mid))`;
function draw() {
  const { tickers: t, matrix: m } = data;
  let hi = null, lo = null;
  t.forEach((a, i) => t.forEach((b, j) => { if (j > i && isNum(m[i][j])) { if (!hi || m[i][j] > hi.v) hi = { a, b, v: m[i][j] }; if (!lo || m[i][j] < lo.v) lo = { a, b, v: m[i][j] }; } }));
  render('#corr-plot', html`${hi && t.length > 2 ? html`<p class="verdict">${hi.a} and ${hi.b} move together the most (${dec(hi.v)}). ${lo.a} and ${lo.b} the least (${dec(lo.v)}).</p>` : ''}
    <p class="legend-line"><span class="ramp"><span>−1, opposite</span><i></i><span>+1, together</span></span><span>Near 0 means little link.</span></p>
    <div class="scroll-x" tabindex="0" role="region" aria-label="Correlation table"><table class="matrix" style="min-width:${72 + t.length * 54}px"><thead><tr><td></td>${t.map((s) => html`<th scope="col">${s}</th>`)}</tr></thead><tbody>${t.map((a, i) => html`<tr><th scope="row">${a}</th>${t.map((b, j) => (i === j ? html`<td class="self">1</td>` : isNum(m[i][j]) ? html`<td style="${cell(m[i][j])}" title="${a} and ${b}: ${dec(m[i][j])}">${dec(m[i][j])}</td>` : html`<td class="self" title="Not enough shared history">—</td>`))}</tr>`)}</tbody></table></div>
    <p class="disclaimer">${term('correlation')} of ${data.basis || 'daily prices'}${data.observations ? ` over ${data.observations} trading days` : ''}. ${data.note ? `${data.note} ` : ''}${data.missing?.length ? `No prices for ${data.missing.join(', ')}. ` : ''}It describes the recent past, and stocks tend to move together more in a crash, when you least want them to.</p>`);
}
on('click', { corrRefresh: () => load() });
listen('watchlist', () => { data = null; });
