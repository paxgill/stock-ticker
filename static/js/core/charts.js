// Plotly wrapper: loads the vendored bundle on first use and redraws on theme change
import { html, render } from './dom.js';

const PLOTLY = document.documentElement.dataset.plotly || '/vendor/plotly/plotly-finance.min.js';
// Fetches it ahead of the first chart without running it. Skipped if the browser is saving data.
export function warmPlotly() {
  if (window.Plotly || loader || navigator.connection?.saveData) return;
  const l = document.createElement('link');
  Object.assign(l, { rel: 'prefetch', as: 'script', href: PLOTLY });
  document.head.append(l);
}

let loader = null;
function plotly() {
  if (window.Plotly) return Promise.resolve(window.Plotly);
  loader ||= new Promise((ok, no) => {
    const s = document.createElement('script');
    s.src = PLOTLY;
    s.onload = () => (window.Plotly ? ok(window.Plotly) : no(new Error('chart library')));
    s.onerror = () => { loader = null; s.remove(); no(new Error('chart library')); };
    document.head.append(s);
  });
  return loader;
}

// For when a chart is about to be asked for, so the library and the prices come at the same time
export const readyPlotly = () => { plotly().catch(() => {}); };

export function colors() {
  const cs = getComputedStyle(document.documentElement);
  const v = (n) => cs.getPropertyValue(n).trim();
  return {
    surface: v('--page'), raised: v('--raised'), text: v('--ink-2'), ink: v('--ink'), grid: v('--rule'), accent: v('--series-1'),
    series: [v('--series-1'), v('--series-2'), v('--series-3'), v('--series-4')], up: v('--up'), down: v('--down'), muted: v('--ink-3'),
  };
}
export const small = () => matchMedia('(max-width: 640px)').matches;
const touch = () => matchMedia('(pointer: coarse)').matches;

const live = new Map(); // element -> builder

// build(colors) returns { data, layout, config }
export async function plot(target, build, label) {
  const el = typeof target === 'string' ? document.getElementById(target) : target;
  if (!el) return;
  sweep();
  live.set(el, build);
  if (label) { el.setAttribute('role', 'img'); el.setAttribute('aria-label', label); }
  let P;
  try { P = await plotly(); } catch {
    render(el, html`<p class="muted">The chart library could not be loaded. The numbers are still in the table below.</p>`);
    return;
  }
  if (!el.isConnected || live.get(el) !== build) return;
  await draw(P, el, build);
}

async function draw(P, el, build) {
  const c = colors();
  const { data, layout = {}, config = {} } = build(c);
  const axis = { gridcolor: c.grid, linecolor: c.grid, zerolinecolor: c.muted, tickcolor: c.grid, automargin: true, fixedrange: touch() };
  const base = {
    paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: 'rgba(0,0,0,0)', autosize: true,
    font: { family: "'JetBrains Mono', ui-monospace, monospace", color: c.text, size: 11 },
    margin: { l: 48, r: 14, t: 12, b: 32 }, hovermode: 'x unified', dragmode: touch() ? false : 'zoom',
    hoverlabel: { bgcolor: c.raised, bordercolor: c.grid, font: { color: c.ink, size: 11 } },
    legend: { orientation: 'h', x: 0, y: 1.02, yanchor: 'bottom', bgcolor: 'rgba(0,0,0,0)' },
  };
  const full = { ...base, ...layout };
  for (const k of new Set(['xaxis', 'yaxis', ...Object.keys(layout).filter((x) => /^[xy]axis/.test(x))])) full[k] = { ...axis, ...(k[0] === 'x' ? { spikethickness: 1, spikecolor: c.muted, spikedash: 'dot' } : {}), ...layout[k] };
  if (el.querySelector('.state')) el.replaceChildren();
  await P.react(el, data, full, { responsive: true, displayModeBar: false, ...config });
}

export async function retheme() {
  if (!window.Plotly) return;
  for (const [el, build] of live) {
    if (!el.isConnected) { dropChart(el); continue; }
    await draw(window.Plotly, el, build);
  }
}
// Plotly keeps a resize listener for each chart, so charts that left the page have to be purged
function sweep() { for (const el of live.keys()) if (!el.isConnected) dropChart(el); }
export function dropChart(el) { if (el && window.Plotly && el.data) window.Plotly.purge(el); live.delete(el); }

// Name printed at the end of a line, so the reader does not have to match colours
export const endLabel = (x, y, text, color) => ({ x, y, text, xref: 'x', yref: 'y', xanchor: 'right', yanchor: 'bottom', showarrow: false, font: { color, size: 11 } });
