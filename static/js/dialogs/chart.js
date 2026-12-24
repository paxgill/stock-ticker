// One stock in detail: price chart, company, options, biggest days
import { api, seg } from '../core/api.js';
import { $, html, on, render, safeUrl } from '../core/dom.js';
import { S, emit, find } from '../core/state.js';
import { compact, dec, isNum, longDate, money, move, pct, signedPct, tone, price, unit as unitOf } from '../core/format.js';
import { term } from '../core/glossary.js';
import { dropChart, plot, readyPlotly, small } from '../core/charts.js';
import { busy, dataTable, dialog, failed, icon, loading, notice, press, segmented, selectTab, tabs, toast } from '../core/ui.js';
import { mountOptions } from './optionspanel.js';
import { addTicker, dropTicker } from '../views/dashboard.js';
import { refreshQuotes } from '../refresh.js';

let sym = null, range = '1Y', data = null, ticket = 0, tab = 'price';
const show = { ma20: true, ma50: true, ma200: true };
const RANGES = ['1W', '1M', '3M', '6M', '1Y', '3Y', '5Y'];

export function openChart(symbol) {
  sym = symbol; range = '1Y'; data = null; tab = 'price';
  readyPlotly();
  dialog('chart-modal', { title: symbol, size: 'dlg-l', onClose: () => { ticket++; dropChart($('#plotly-chart')); dropChart($('#opt-iv-chart')); },
    head: html`<span id="chart-quote" class="row">${quote()}</span>`,
    body: html`${tabs('ct', [['price', 'Price'], ['company', 'Company'], ['options', 'Options'], ['moves', 'Biggest days']], 'price', `${symbol} details`)}<div id="ct-pane" role="tabpanel"></div>` });
  pane('price');
}
function quote() {
  const q = S.quotes[sym];
  return html`${q?.price ? html`<span class="live">${price(q.price, q.currency)}</span>${small() ? '' : move(q.change, signedPct(q.pct_change, 2))}` : ''}${find(sym) ? html`<button type="button" class="btn-icon" data-click="editTicker" data-sym="${sym}" aria-label="Edit tier, tags, notes and alert for ${sym}">${icon('edit', 17)}</button>${small() ? html`<button type="button" class="btn-icon" data-click="chartDrop" aria-label="Remove ${sym}">${icon('minus', 17)}</button>` : ''}` : html`<button type="button" class="btn btn-s" data-click="chartAdd">${icon('plus', 15)} Watch</button>`}`;
}
function pane(k) {
  tab = k; selectTab('ct', k); dropChart($('#plotly-chart'));
  if (k === 'price') pricePane(); else if (k === 'company') companyPane(); else if (k === 'options') mountOptions($('#ct-pane'), sym); else movesPane();
}

// Price
const unit = () => (range === '1W' ? 'hour' : range === '3Y' || range === '5Y' ? 'week' : 'day');
function pricePane() {
  render('#ct-pane', html`<div class="chart-bar">${segmented('chartRange', RANGES.map((r) => [r, r]), range, 'Period')}<span class="row" id="ma-box"></span><button type="button" class="btn btn-s wide-only" data-click="chartReset">Reset zoom</button></div>
    <div class="readout" id="chart-readout"></div><div id="chart-holder">${loading('Getting the price history')}</div><div id="chart-flags" style="margin-top:14px"></div>`);
  maBox();
  if (data?.range === range && data.symbol === sym) draw(); else loadPrice();
}
const maBox = () => render('#ma-box', html`${[['ma20', 20, 1], ['ma50', 50, 2], ['ma200', 200, 3]].map(([k, n, i]) => html`<label class="check"><input type="checkbox" id="${k}-toggle" data-change="chartMa" data-ma="${k}" ${show[k] ? 'checked' : ''}><span><i class="swatch" style="border-color:var(--series-${i});border-top-style:${['solid', 'dashed', 'dotted'][i - 1]}"></i>${n}-day<span class="wide-only"> average</span></span></label>`)}`);
async function loadPrice() {
  const mine = ++ticket;
  render('#chart-holder', loading('Getting the price history'));
  $('#chart-readout').replaceChildren();
  $('#chart-flags').replaceChildren();
  maBox();
  try {
    const r = await api.get(`/api/chart/${seg(sym)}?range=${range}`);
    if (mine !== ticket) return;
    data = r;
    if (tab === 'price') draw();
  } catch (e) { if (mine === ticket && $('#chart-holder')) render('#chart-holder', failed(e, 'chartRetry')); }
}
function draw() {
  const d = data;
  render('#chart-flags', html`${d.note ? notice(d.note, 'warn') : ''}${d.stale ? notice('Live prices are not available, so this is the last saved history.', 'warn') : ''}${d.strong_buy ? notice(html`<b>Strong buy flag.</b> ${d.strong_buy_note || 'Sales and profit are growing, and a faster average is rising toward a slower one. It is a rule of thumb with no proven record, so treat it as a reason to look closer.'}`, 'warn') : ''}${d.convergence?.length ? html`<p class="row" style="margin-bottom:10px">${d.convergence.map((c) => html`<span class="tag tag-hot">${String(c.label).replace('→', ' and ').replace('Converging', 'converging')}${{ bullish: ' from below', bearish: ' from above' }[c.direction] || ''}${isNum(c.gap_pct) ? `, ${pct(c.gap_pct, 2)} apart` : ''}</span>`)}</p>` : ''}`);
  const last = d.close.at(-1), first = d.close.find(isNum), ch = (last / first - 1) * 100;
  render('#chart-holder', html`<div id="plotly-chart" tabindex="0"></div><p class="fine">Hollow candles closed higher than they opened, solid ones lower. Bright volume bars are busier than usual. Prices and averages are adjusted for dividends: older ones are lowered by what has been paid out since, so other sites may show slightly higher ones.${d.ma200?.some(isNum) ? html` The bottom panel is ${term('oscillator', 'the gap between the 50 and 200 averages')}.` : ''}</p>${dataTable('Show the last 30 as a table', ['Date', 'Open', 'High', 'Low', 'Close', 'Volume'], d.dates.map((x, i) => [x, price(d.open[i]), price(d.high[i]), price(d.low[i]), price(d.close[i]), compact(d.volume[i])]).slice(-30).reverse())}`);
  plot('plotly-chart', build, `${sym} ${range} candle chart. ${signedPct(ch)} over the period, last price ${price(last, d.currency)}. Use the left and right arrow keys to read each day`);
  read(d.dates.length - 1);
  watch($('#plotly-chart'));
}

// The line above the chart gives the numbers of the bar under the pointer or finger, the latest one
// otherwise. A box on top of the chart would cover the part someone is looking at.
let at = 0;
function read(i) {
  const d = data, prev = d.close[i - 1], ch = i === d.close.length - 1 && isNum(d.day_pct) ? d.day_pct : isNum(prev) ? (d.close[i] / prev - 1) * 100 : null, cell = (k, v) => html`<span><i>${k}</i>${v}</span>`;
  at = i;
  render('#chart-readout', html`<b>${/ \d\d:/.test(d.dates[i]) || d.dates[i].length > 10 ? `${longDate(d.dates[i])} ${d.dates[i].slice(11, 16)}` : `${unit() === 'week' ? 'Week of ' : ''}${longDate(d.dates[i])}`}</b>${cell('Close', price(d.close[i], d.currency))}${isNum(ch) ? move(ch, signedPct(ch, 2)) : ''}${cell('Open', price(d.open[i]))}${cell('High', price(d.high[i]))}${cell('Low', price(d.low[i]))}${cell('Volume', compact(d.volume[i]))}`);
}
function watch(el) {
  const line = document.createElement('div');
  line.className = 'crosshair';
  line.hidden = true;
  const mark = (i) => {
    const xa = el._fullLayout?.xaxis;
    if (!xa) return;
    const x = xa.d2p(data.dates[i]);
    line.hidden = !(x >= 0 && x <= xa._length);
    line.style.transform = `translateX(${xa._offset + x}px)`;
    if (line.parentNode !== el) el.append(line);
    if (i !== at) read(i);
  };
  const move_ = (e) => {
    const xa = el._fullLayout?.xaxis;
    if (!xa || e.target.closest?.('button, a')) return;
    const px = e.clientX - el.getBoundingClientRect().left - xa._offset;
    let lo = 0, hi = data.dates.length - 1;          // the bars are in order, so halve the gap
    while (hi - lo > 1) { const m = (lo + hi) >> 1; if (xa.d2p(data.dates[m]) < px) lo = m; else hi = m; }
    mark(Math.abs(xa.d2p(data.dates[lo]) - px) < Math.abs(xa.d2p(data.dates[hi]) - px) ? lo : hi);
  };
  const off = () => { line.hidden = true; if (data && $('#chart-readout')) read(data.dates.length - 1); };
  el.addEventListener('pointermove', move_);
  el.addEventListener('pointerdown', move_);
  el.addEventListener('pointerleave', (e) => { if (e.pointerType === 'mouse') off(); });      // a finger that lets go keeps the reading
  el.addEventListener('blur', off);
  el.addEventListener('keydown', (e) => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (!step) return;
    e.preventDefault();
    mark(Math.max(0, Math.min(data.dates.length - 1, at + step * (e.shiftKey ? 10 : 1))));
  });
}

// Hourly bars side by side, with the date under the first bar of each day. A date axis would leave nights,
// weekends and holidays empty.
const latest = (l) => l.filter(isNum).at(-1);
const hours = (x) => { const first = x.filter((t, i) => i === 0 || t.slice(0, 10) !== x[i - 1].slice(0, 10)); return { type: 'category', tickmode: 'array', tickvals: first, ticktext: first.map((t) => longDate(t).replace(/, \d+$/, '')), tickangle: 0 }; };
function build(c) {
  const d = data, x = d.dates, up = c.up, dn = c.down, gapOn = d.ma200?.some(isNum) && d.ma50?.some(isNum), m = small();
  const traces = [{ type: 'candlestick', x, open: d.open, high: d.high, low: d.low, close: d.close, name: sym, increasing: { line: { color: up, width: 1.2 }, fillcolor: c.raised }, decreasing: { line: { color: dn, width: 1.2 }, fillcolor: dn }, whiskerwidth: 0, showlegend: false }];
  [['ma20', 0, 'solid'], ['ma50', 1, 'dash'], ['ma200', 2, 'dot']].forEach(([k, i, dash]) => { if (d[k]?.some(isNum) && show[k]) traces.push({ type: 'scatter', mode: 'lines', x, y: d[k], name: `${k.slice(2)}-day`, line: { color: c.series[i], width: 1.7, dash }, connectgaps: false }); });
  const busyAt = d.avg_vol30 || Infinity;
  traces.push({ type: 'bar', x, y: d.volume, yaxis: 'y2', name: 'Volume', showlegend: false, marker: { color: d.volume.map((v, i) => `${i && d.close[i] < d.close[i - 1] ? dn : up}${v > busyAt ? 'CC' : '55'}`) } });
  if (gapOn) {
    const gap = x.map((_, i) => (isNum(d.ma50[i]) && isNum(d.ma200[i]) ? Math.round((d.ma50[i] - d.ma200[i]) * 100) / 100 : null));
    traces.push({ type: 'bar', x, y: gap, yaxis: 'y3', name: '50 minus 200', showlegend: false, marker: { color: gap.map((g, i) => (g == null ? c.grid : gap[i - 1] == null || g >= gap[i - 1] ? `${up}AA` : `${dn}AA`)) } });
    const cross = gap.map((g, i) => i).filter((i) => gap[i] != null && gap[i - 1] != null && (gap[i - 1] < 0) !== (gap[i] < 0));
    if (cross.length) traces.push({ type: 'scatter', mode: 'markers', x: cross.map((i) => x[i]), y: cross.map(() => 0), yaxis: 'y3', name: 'Crossover', showlegend: false, marker: { symbol: 'diamond', size: 9, color: c.accent, line: { color: c.raised, width: 2 } }, hovertemplate: 'Averages cross<extra></extra>' });
  }
  const week = range === '1W', breaks = week ? [] : unit() === 'day' ? [{ bounds: ['sat', 'mon'] }] : [];
  // On short ranges a far-off average would squash the candles flat, so fit the axis to the price
  const lo = Math.min(...d.low.filter(isNum)), hi = Math.max(...d.high.filter(isNum)), room = (hi - lo || hi * 0.02) * 0.12;
  const tight = ['1W', '1M', '3M'].includes(range) ? { range: [lo - room, hi + room] } : {};
  const ax = { side: 'right', automargin: false };
  return { data: traces, config: { scrollZoom: !m && matchMedia('(pointer: fine)').matches }, layout: {
    margin: { l: 6, r: m ? 48 : 62, t: !['1Y', '3Y', '5Y'].includes(range) || m ? 10 : 34, b: 26 }, showlegend: false, bargap: 0.25, hovermode: false,
    xaxis: { ...(week ? hours(x) : { type: 'date', rangebreaks: breaks, nticks: m ? 4 : 9 }), rangeslider: { visible: false }, automargin: false, anchor: gapOn ? 'y3' : 'y2',
      ...(!['1Y', '3Y', '5Y'].includes(range) || m ? {} : { rangeselector: { x: 0, y: 1.01, yanchor: 'bottom', bgcolor: c.surface, activecolor: c.grid, bordercolor: c.grid, borderwidth: 1, font: { color: c.text, size: 11 }, buttons: [...(range === '1Y' ? [[1, '1M', 'month'], [3, '3M', 'month'], [6, '6M', 'month']] : [[6, '6M', 'month'], [1, '1Y', 'year']]).map(([n, label, step]) => ({ count: n, label, step, stepmode: 'backward' })), { count: 1, label: 'YTD', step: 'year', stepmode: 'todate' }, { step: 'all', label: 'All' }] } }) },
    yaxis: { ...ax, ...tight, domain: gapOn ? [0.36, 1] : [0.22, 1], tickprefix: unitOf(d.currency), hoverformat: latest(d.close) < 1 ? '.4f' : ',.2f' }, yaxis2: { ...ax, domain: gapOn ? [0.19, 0.32] : [0, 0.17], showgrid: false, nticks: 3 }, ...(gapOn ? { yaxis3: { ...ax, hoverformat: '.2f', domain: [0, 0.15], showgrid: false, zeroline: true, nticks: 3 } } : {}),
    annotations: (d.annotations || []).map((a) => ({ x: week ? x.find((t) => t.startsWith(a.date)) ?? a.date : a.date, y: a.price, text: a.type === 'golden_cross' ? 'Golden cross' : 'Death cross', showarrow: true, arrowhead: 2, arrowsize: 0.8, arrowcolor: c.ink, ax: 0, ay: a.type === 'golden_cross' ? -38 : 38, bgcolor: c.raised, bordercolor: c.muted, borderpad: 4, font: { color: c.ink, size: 11 } })) } };
}

// Company
async function companyPane() {
  const at = sym;
  render('#ct-pane', html`<div id="co-flags"></div><section class="sec"><h3>At a glance</h3><div id="co-now">${loading('Getting the numbers', 1)}</div></section><section class="sec"><h3>Trends</h3><div id="co-trend">${loading('Reading the quarterly reports', 2)}</div></section><section class="sec"><h3>Official filings</h3><div id="co-filings">${loading('Asking the SEC', 1)}</div></section><section class="sec" id="co-news"></section>`);
  const here = () => sym === at && tab === 'company' && $('#co-now');
  (data?.fundamentals ? Promise.resolve(data) : api.get(`/api/chart/${seg(at)}?range=1Y`)).then((r) => { if (here()) glance(r); }).catch((e) => { if (here()) render('#co-now', html`<p class="muted">${e.message}</p>`); });
  api.get(`/api/fundamentals/${seg(at)}`).then((r) => { if (here()) trends(r); }).catch((e) => { if (here()) render('#co-trend', html`<p class="muted">${e.message}</p>`); });
  api.get(`/api/filings/${seg(at)}`).then((r) => { if (here()) filings(r); }).catch((e) => { if (here()) render('#co-filings', html`<p class="muted">${e.message}</p>`); });
  api.get(`/api/news/${seg(at)}`).then((r) => { if (here() && r.articles?.length) news(r); }).catch(() => {});
}
const tick = (v) => (v === true ? html`<span class="up">✓ yes</span>` : v === false ? html`<span class="down">✕ no</span>` : 'unknown');
function glance(r) {
  const f = r.fundamentals || {}, p = (v) => (isNum(v) ? signedPct(v * 100) : '—');
  render('#co-now', html`<dl class="stats"><div><dt>Sales growth</dt><dd class="${tone(f.revenue_growth)}">${p(f.revenue_growth)}</dd></div><div><dt>Profit growth</dt><dd class="${tone(f.earnings_growth)}">${p(f.earnings_growth)}</dd></div><div><dt>${term('margin')}</dt><dd class="${tone(f.profit_margins)}">${isNum(f.profit_margins) ? pct(f.profit_margins * 100) : '—'}</dd></div><div><dt>${term('fpe')}</dt><dd>${dec(f.forward_pe, 1)}</dd></div><div><dt>Market value</dt><dd>${compact(f.market_cap, unitOf(f.currency))}</dd></div><div><dt>${term('beta')}</dt><dd>${dec(f.beta)}</dd></div><div><dt>52-week high</dt><dd>${price(f['52w_high'], f.currency)}</dd></div><div><dt>52-week low</dt><dd>${price(f['52w_low'], f.currency)}</dd></div><div><dt>Dividend yield</dt><dd>${isNum(f.dividend_yield) ? pct(f.dividend_yield * 100, 2) : '—'}</dd></div><div><dt>Sector</dt><dd class="words">${f.sector || '—'}</dd></div></dl>
    ${f.data_source === 'fmp' ? html`<p style="margin-top:10px">Last three quarters: sales growing ${tick(f.revenue_3q_growth)}, profit growing ${tick(f.earnings_3q_growth)}, positive ${term('fcf', 'free cash flow')} ${tick(f.fcf_positive)}.</p>` : ''}<p class="fine" style="margin-top:8px">Source: ${{ fmp: 'Financial Modeling Prep', yfinance: 'Yahoo Finance', sec: 'SEC filings' }[f.data_source] || f.data_source || 'Yahoo Finance'}.</p>`);
}
function trends(r) {
  const sets = [['revenue', 'Sales'], ['net_income', 'Profit'], ['fcf', term('fcf')]].filter(([k]) => r[k]?.some((q) => isNum(q.value)));
  if (!sets.length) { render('#co-trend', html`<p class="muted">${r.reason || 'No quarterly reports were found. Funds and many foreign companies do not file them.'}</p>`); return; }
  const cur = unitOf(r.currency);
  const m = Object.entries(r.margins || {}).filter(([, v]) => isNum(v));
  render('#co-trend', html`<div class="two">${sets.map(([k, name]) => { const q = r[k].filter((x) => isNum(x.value)), top = Math.max(...q.map((x) => Math.abs(x.value))), last = q.at(-1); return html`<div><h4 class="lbl">${name}</h4><p><b class="num" style="font-size:1.2rem">${compact(last.value, cur)}</b> <span class="fine">${last.period}${isNum(last.yoy) ? html`, ${move(last.yoy, signedPct(last.yoy))} ${term('yoy', 'on a year ago')}` : ''}</span></p><div class="qbars" role="img" aria-label="${q.map((x) => `${x.period} ${compact(x.value, cur)}`).join(', ')}">${q.map((x) => html`<div title="${x.period}: ${compact(x.value, cur)}${isNum(x.yoy) ? `, ${signedPct(x.yoy)} on a year ago` : ''}"><i class="${x.value < 0 ? 'neg' : ''}" style="height:${Math.max(2, (Math.abs(x.value) / top) * 72)}px"></i></div>`)}</div><div class="qends"><span>${q[0].period}</span><span>${last.period}</span></div></div>`; })}</div>
    ${m.length ? html`<p style="margin-top:14px">Margins: ${m.map(([k, v], i) => html`${i ? ', ' : ''}${k === 'fcf' ? 'free cash flow' : k.replace(/_/g, ' ')} <b class="num">${pct(v)}</b>`)}.</p>` : ''}
    ${dataTable('Show as a table', ['Quarter', ...sets.map(([, n]) => n)], r[sets[0][0]].map((q) => [q.period, ...sets.map(([k]) => compact(r[k].find((x) => x.period === q.period)?.value, cur))]).reverse())}
    <p class="fine" style="margin-top:8px">Source: ${{ sec: 'company reports filed with the SEC', fmp: 'Financial Modeling Prep', yfinance: 'Yahoo Finance' }[r.source] || 'unknown'}${r.as_of ? `, as of ${longDate(r.as_of)}` : ''}.</p>`);
}
const FORMS = { '10-K': 'Annual report', '10-Q': 'Quarterly report', '8-K': 'News the company must report', 4: 'Insider bought or sold', 'DEF 14A': 'Shareholder vote papers', '20-F': 'Annual report, foreign company', '6-K': 'News, foreign company' };
function filings(r) {
  if (!r.enabled) { render('#co-filings', html`<p class="muted">${r.reason || 'This is off on this server.'}</p>`); return; }
  if (!r.filings?.length) { render('#co-filings', html`<p class="muted">${r.reason || 'No recent filings were found for this ticker.'}</p>`); return; }
  render('#co-filings', html`<div class="scroll-x"><table class="tbl"><thead><tr><th scope="col">Filed</th><th scope="col" class="l">Form</th><th scope="col" class="l">What it is</th></tr></thead><tbody>${r.filings.slice(0, 12).map((f) => html`<tr><td>${longDate(f.filed)}</td><td class="l"><a href="${safeUrl(f.url)}" target="_blank" rel="noopener noreferrer">${f.form}</a></td><td class="l">${f.title && f.title !== f.form ? f.title : FORMS[f.form] || ''}</td></tr>`)}</tbody></table></div>`);
}
const news = (r) => render('#co-news', html`<h3>News</h3><ul>${r.articles.map((a) => html`<li class="setrow"><div><a href="${safeUrl(a.url)}" target="_blank" rel="noopener noreferrer">${a.headline}</a><p>${a.source} ${a.time_ago || ''}</p></div><span class="tag">${{ bull: '▲ sounds positive', bear: '▼ sounds negative' }[a.sentiment] || 'neutral wording'}</span></li>`)}</ul><p class="fine" style="margin-top:8px">The tone is a simple word count on the headline.</p>`);

// Biggest one-day moves
const mv = { type: 'surge', period: '1y' };
async function movesPane() {
  render('#ct-pane', html`<div class="chart-bar">${segmented('mvType', [['surge', 'Biggest gains'], ['crash', 'Biggest falls']], mv.type, 'Direction')}<label class="row">Over <select data-change="mvPeriod" style="width:auto">${[['3mo', '3 months'], ['1y', '1 year'], ['3y', '3 years'], ['5y', '5 years'], ['max', 'all history']].map(([k, t]) => html`<option value="${k}" ${mv.period === k ? 'selected' : ''}>${t}</option>`)}</select></label></div><div id="mv-body" style="margin-top:16px">${loading('Searching the price history')}</div>`);
  const mine = ++ticket;
  try {
    const r = await api.get(`/api/surge-crash/${seg(sym)}?type=${mv.type}&n=12&period=${mv.period}`);
    if (mine !== ticket || !$('#mv-body')) return;
    const top = Math.max(...r.results.map((x) => Math.abs(x.change)), 0.01);
    render('#mv-body', r.results.length ? html`<table class="tbl"><thead><tr><th scope="col">Date</th><th scope="col"></th><th scope="col">One-day move</th></tr></thead><tbody>${r.results.map((x) => html`<tr><td>${longDate(x.date)}</td><td><div class="bars" aria-hidden="true"><i style="width:${(Math.abs(x.change) / top) * 100}%"></i></div></td><td>${move(x.change, signedPct(x.change, 2))}</td></tr>`)}</tbody></table><p class="disclaimer">A few days often account for most of a stock’s yearly return, in both directions. That is why getting in and out at the right time is so hard.</p>` : html`<p class="muted">No ${mv.type === 'surge' ? 'gains' : 'falls'} in this period.</p>`);
  } catch (e) { if (mine === ticket && $('#mv-body')) render('#mv-body', failed(e, 'mvRetry')); }
}
on('click', {
  ct: (el) => pane(el.dataset.key), chartRetry: () => loadPrice(), mvRetry: () => movesPane(),
  chartRange: (el) => { range = el.dataset.key; press(el); loadPrice(); },
  chartReset: () => { if (data && $('#plotly-chart')) plot('plotly-chart', build); },
  chartDrop: () => { const s = sym; $('#chart-modal').close(); dropTicker(s).catch(() => {}); },
  chartAdd: (el) => busy(el, 'Adding', async () => { try { await addTicker(sym); toast(`${sym} added.`, 'ok'); emit('watchlist'); await refreshQuotes({ quiet: true }); } catch (e) { toast(e.message, 'error'); } }).then(() => { if ($('#chart-quote')) render('#chart-quote', quote()); }),
  mvType: (el) => { mv.type = el.dataset.key; movesPane(); },
});
on('change', { chartMa: (el) => { show[el.dataset.ma] = el.checked; if (data && $('#plotly-chart')) plot('plotly-chart', build); }, mvPeriod: (el) => { mv.period = el.value; movesPane(); } });
