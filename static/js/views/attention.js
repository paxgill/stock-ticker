// The top of the dashboard: what moved, and which stocks have something worth a look and why.
// It only repeats facts. Nothing in here says what a price will do next.
import { html } from '../core/dom.js';
import { S, store, suggestionFor } from '../core/state.js';
import { isNum, longDate, marketSession, move, nyDate, price, signedMoney, signedPct, tone } from '../core/format.js';

export const when = (d) => (d === 0 ? 'today' : d === 1 ? 'tomorrow' : `in ${d} days`);

// The price to show for a stock. Until the whole quote is here it can be from the quick first
// request, which has a price and today's change and nothing else.
export function shown(sym) {
  const q = S.quotes[sym], first = S.first[sym];
  if (!first || (q && !q.error && !S.saved)) return q;
  return { ...(q && !q.error ? q : { waiting: true }), ...first, stale: false, old: !!q && !q.error };
}

const WORD = { BUY: 'Buy', SELL: 'Sell', HOLD: 'Hold' };
// Which way the rules leaned on the last earlier day this browser looked. Other settings start over.
export function rememberSignals() {
  const id = JSON.stringify(S.activeProfile), day = nyDate();
  let m = store.get('pg_signals');
  if (!m || m.id !== id) m = { id, day, now: {}, before: {}, since: null };
  if (m.day !== day) Object.assign(m, { before: m.now, since: m.day, day, now: {} });
  for (const s of S.suggestions || []) m.now[s.symbol] = s.signal;
  store.set('pg_signals', m);
}

function reasons(t, m) {
  const q = shown(t.symbol), x = S.details[t.symbol] || {}, s = suggestionFor(t.symbol), out = [];
  if (!q || q.error || q.stale) return out;
  const add = (rank, text) => out.push({ rank, text });
  if (S.triggered.has(t.symbol)) add(0, `your alert: ${t.alert_direction} ${price(t.alert_price, q.currency)}`);
  const usual = s?.regime?.atr_pct, big = Math.abs(q.pct_change);
  if (isNum(usual) && usual > 0 ? big > Math.max(usual, 1) : big >= 5) add(1, isNum(usual) && usual > 0 ? `a big move for this stock, which usually moves within ${usual.toFixed(1)}% a day` : 'a big move');
  const was = m?.before?.[t.symbol];
  if (s && was && WORD[was] && was !== s.signal) add(2, `the rules went from ${WORD[was]} to ${WORD[s.signal]} since ${longDate(m.since).replace(/, \d+$/, '')}`);
  if (!q.waiting && isNum(x.high_52w) && q.price >= x.high_52w * 0.995) add(3, 'at its highest price in a year');
  if (!q.waiting && isNum(x.low_52w) && q.price <= x.low_52w * 1.005) add(3, 'at its lowest price in a year');
  // During the day this is an estimate from the volume so far, and in the first hour that says little
  const open = marketSession().key === 'open', early = open && new Date().toLocaleTimeString('en-GB', { timeZone: 'America/New_York' }) < '10:30';
  if (isNum(q.rvol) && q.rvol >= 2 && !early) add(4, `${open ? 'on pace for ' : ''}${q.rvol.toFixed(1)} times its usual volume`);
  if (isNum(x.days_to_earn) && x.days_to_earn >= 0 && x.days_to_earn <= 14) add(x.days_to_earn <= 2 ? 1 : 5 + x.days_to_earn / 100, `reports earnings ${when(x.days_to_earn)}`);
  return out.sort((a, b) => a.rank - b.rank);
}

// Prices before the opening bell are from the day before, so "today" would be wrong
function dayName(list) {
  const day = list.map((q) => q.last_trade).filter(Boolean).sort().at(-1);
  return !day || day === nyDate() ? 'today' : `on ${new Date(`${day}T12:00:00`).toLocaleDateString('en-US', { weekday: 'long' })}`;
}
function holdings() {
  let sum = 0;
  for (const p of S.portfolio) {
    const q = S.quotes[p.symbol], rate = !q?.currency || q.currency === 'USD' ? 1 : q.usd_rate;
    if (!q || q.error || q.stale || S.saved || !isNum(q.change) || !isNum(rate)) return null;
    // A position bought today only moved since it was bought
    if (p.date_acquired === nyDate()) return null;
    sum += q.change * p.shares * rate;
  }
  return S.portfolio.length ? sum : null;
}

const FEW = 4;
export function attention(open) {
  const list = S.watchlist.map((t) => ({ t, q: shown(t.symbol) })).filter(({ q }) => q && !q.error && !q.stale && isNum(q.pct_change));
  if (!list.length) return S.watchlist.length && !S.quoteError && !Object.keys(S.quotes).length ? html`<section class="look"><h2>What needs a look</h2><p class="muted">Getting the prices</p></section>` : html``;
  const m = store.get('pg_signals');
  const rows = list.map(({ t, q }) => ({ t, q, why: reasons(t, m) })).filter((r) => r.why.length)
    .sort((a, b) => a.why[0].rank - b.why[0].rank || Math.abs(b.q.pct_change) - Math.abs(a.q.pct_change));
  const up = list.filter(({ q }) => q.change > 0).length, down = list.filter(({ q }) => q.change < 0).length;
  const top = list.reduce((a, b) => (Math.abs(b.q.pct_change) > Math.abs(a.q.pct_change) ? b : a));
  const day = dayName(list.map(({ q }) => q)), mine = holdings(), live = marketSession().key === 'open';
  const cut = open || rows.length <= FEW + 1 ? rows : rows.slice(0, FEW);
  return html`<section class="look" aria-labelledby="look-h"><h2 id="look-h">What needs a look</h2>
    <p>${up} up and ${down} down ${day}${live && day === 'today' ? ' so far' : ''}. ${list.length > 1 ? html`Biggest move: <b>${top.t.symbol}</b> ${move(top.q.change, signedPct(top.q.pct_change, 2))}. ` : ''}${mine === null ? '' : html`<a href="#portfolio">Your holdings</a>: <span class="num ${tone(mine)}">${signedMoney(mine)}</span>.`}</p>
    ${rows.length ? html`<ul>${cut.map(({ t, q, why }) => html`<li><button type="button" data-click="chart" data-sym="${t.symbol}"><b>${t.symbol}</b><span class="why ${why[0].rank <= 1 ? 'hot' : ''}">${why.map((w, i) => `${i ? '; ' : ''}${i ? w.text : w.text[0].toUpperCase() + w.text.slice(1)}`)}</span>${move(q.change, signedPct(q.pct_change, 2))}</button></li>`)}</ul>${cut.length < rows.length ? html`<button type="button" class="link" data-click="lookAll">Show ${rows.length - cut.length} more</button>` : ''}`
      : S.suggestions ? html`<p class="muted">Nothing unusual. No alerts, big moves, new highs or lows, or earnings in the next two weeks.</p>` : ''}</section>`;
}
