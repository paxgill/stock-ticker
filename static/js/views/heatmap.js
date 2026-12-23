import { api } from '../core/api.js';
import { html, on, render } from '../core/dom.js';
import { S } from '../core/state.js';
import { clock, isNum, move, signedPct, price } from '../core/format.js';
import { failed, icon, loading } from '../core/ui.js';

let data = null, at = 0, timer = null;
export function show(el) {
  render(el, html`<header class="page-head"><div><h1>Sector heatmap</h1><p>How the 11 parts of the S&P 500 moved in the latest session, measured by the fund that tracks each one.</p></div>
    <div class="row"><button type="button" class="btn" data-click="heatmapRefresh">${icon('refresh', 16)} Refresh</button></div></header><div id="heatmap-body"></div>`);
  if (data) draw(); else render('#heatmap-body', loading('Getting the sectors'));
  if (!data || Date.now() - at > 60000) load();
}
async function load() {
  clearTimeout(timer);
  timer = setTimeout(() => { if (S.view === 'heatmap') load(); }, 300000);
  try {
    const r = await api.get('/api/heatmap');
    if (!r.sectors?.length) throw Object.assign(new Error('No sector prices came back. Yahoo may be limiting requests.'), { code: 'provider_down' });
    data = r; at = Date.now();
    if (S.view === 'heatmap') draw();
  } catch (e) { if (S.view === 'heatmap' && !data) render('#heatmap-body', failed(e, 'heatmapRefresh')); }
}
function draw() {
  const list = data.sectors.filter((s) => isNum(s.pct)).sort((a, b) => b.pct - a.pct);
  const top = Math.max(...list.map((s) => Math.abs(s.pct)), 0.01);
  const avg = list.reduce((a, s) => a + s.pct, 0) / (list.length || 1);
  const up = list.filter((s) => s.pct > 0).length, dn = list.filter((s) => s.pct < 0).length;
  const best = list[0], worst = list[list.length - 1];
  render('#heatmap-body', html`<p class="legend-line" id="heatmap-summary"><span>${up} up, ${dn} down</span><span>Average ${move(avg, signedPct(avg, 2))}</span><span>Best: ${best.name} ${move(best.pct, signedPct(best.pct, 2))}</span><span>Worst: ${worst.name} ${move(worst.pct, signedPct(worst.pct, 2))}</span><span class="muted">Updated ${clock(at)}</span></p>
    <div class="tiles">${list.map((s) => { const k = Math.round(12 + 38 * (Math.abs(s.pct) / top)); return html`<button type="button" class="tile" data-click="chart" data-sym="${s.symbol}" style="background:color-mix(in srgb, var(${s.pct >= 0 ? '--up' : '--down'}) ${s.pct === 0 ? 0 : k}%, var(--page))"><span><b>${s.name}</b><small>${s.symbol} ${price(s.price)}</small></span><span class="fig">${s.pct > 0 ? '▲' : s.pct < 0 ? '▼' : ''} ${signedPct(s.pct, 2)}</span></button>`; })}</div>
    <p class="disclaimer">Sorted from best to worst. Stronger colour means a bigger move compared with the other sectors that day, not a big move in general. Select a tile for its chart.</p>`);
}
on('click', { heatmapRefresh: () => { if (!data) render('#heatmap-body', loading('Getting the sectors')); load(); } });
