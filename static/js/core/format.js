import { html } from './dom.js';

const MINUS = '\u2212';
const num = (v, d) => Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
export const isNum = (v) => typeof v === 'number' && Number.isFinite(v);

// $ for dollars, otherwise the currency's code. GBp is pence, which is how London quotes prices.
export const unit = (cur) => (!cur || cur === 'USD' ? '$' : `${cur}\u00a0`);
// Minus sign goes before the dollar sign
export const money = (v, d = 2, cur = '') => (isNum(v) ? `${v < 0 ? MINUS : ''}${unit(cur)}${num(v, d)}` : '—');
// Share prices under a dollar need more digits
export const price = (v, cur = '') => money(v, isNum(v) && v !== 0 && Math.abs(v) < 1 ? 4 : 2, cur);
export const priceInput = (v) => (!isNum(v) ? '' : v !== 0 && Math.abs(v) < 1 ? String(Number(v.toPrecision(4))) : v.toFixed(2));
export const signedMoney = (v, d = 2, cur = '') => (isNum(v) ? `${v > 0 ? '+' : v < 0 ? MINUS : ''}${unit(cur)}${num(v, d)}` : '—');
export const pct = (v, d = 1) => (isNum(v) ? `${v < 0 ? MINUS : ''}${num(v, d)}%` : '—');
export const signedPct = (v, d = 1) => (isNum(v) ? `${v > 0 ? '+' : v < 0 ? MINUS : ''}${num(v, d)}%` : '—');
export const signedNum = (v, d = 2) => (isNum(v) ? `${v > 0 ? '+' : v < 0 ? MINUS : ''}${num(v, d)}` : '—');
export const dec = (v, d = 2) => (isNum(v) ? `${v < 0 ? MINUS : ''}${num(v, d)}` : '—');
export const count = (v) => (isNum(v) ? v.toLocaleString('en-US', { maximumFractionDigits: 4 }) : '—');

export function compact(v, cur = '') {
  if (!isNum(v)) return '—';
  const a = Math.abs(v);
  const [n, s] = a >= 1e12 ? [a / 1e12, 'T'] : a >= 1e9 ? [a / 1e9, 'B'] : a >= 1e6 ? [a / 1e6, 'M'] : a >= 1e3 ? [a / 1e3, 'K'] : [a, ''];
  return `${v < 0 ? MINUS : ''}${cur}${n >= 100 || s === '' ? n.toFixed(0) : n.toFixed(n >= 10 ? 1 : 2)}${s}`;
}

export const tone = (v) => (!isNum(v) || v === 0 ? '' : v > 0 ? 'up' : 'down');
export const arrow = (v) => (!isNum(v) || v === 0 ? '' : v > 0 ? '▲' : '▼');

// "▲ +1.20%" with the arrow hidden from screen readers, the sign already says it
export const move = (v, text) => html`<span class="move ${tone(v)}"><span aria-hidden="true">${arrow(v)}</span> ${text}</span>`;

export function ago(ms) {
  const s = Math.max(0, Math.round((Date.now() - ms) / 1000));
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}

const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
export const today = () => iso(new Date());
export function daysAgo(n) { const d = new Date(); d.setDate(d.getDate() - n); return iso(d); }
export function yearsAgo(n) { const d = new Date(); d.setFullYear(d.getFullYear() - n); return iso(d); }
export function longDate(s) {
  if (!/^\d{4}-\d{2}-\d{2}/.test(String(s))) return s || '—';
  const [y, m, d] = s.slice(0, 10).split('-').map(Number);
  return new Date(y, m - 1, d).toLocaleDateString('en-US', { day: 'numeric', month: 'short', year: 'numeric' });
}
export const plural = (n, one, many = `${one}s`) => `${count(n)} ${n === 1 ? one : many}`;

export const clock = (ms) => new Date(ms).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });

// Market hours, always in New York time
function ny() {
  const p = Object.fromEntries(new Intl.DateTimeFormat('en-US', {
    timeZone: 'America/New_York', year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: 'numeric', hourCycle: 'h23',
  }).formatToParts(new Date()).map((x) => [x.type, Number(x.value)]));
  return { y: p.year, m: p.month, d: p.day, h: p.hour + p.minute / 60 };
}

// NYSE holidays, worked out from the rules so nobody has to update a list. 'half' closes at 13:00.
export function nyseDay(y, m, d) {
  const at = (mm, dd) => new Date(Date.UTC(y, mm - 1, dd)), key = (t) => t.toISOString().slice(5, 10);
  const day = at(m, d), dow = day.getUTCDay();
  if (dow === 0 || dow === 6) return 'closed';
  const nth = (mm, wd, n) => at(mm, 1 + ((wd - at(mm, 1).getUTCDay() + 7) % 7) + (n - 1) * 7);
  const move = (mm, dd) => { const t = at(mm, dd), w = t.getUTCDay(); return at(mm, dd + (w === 6 ? -1 : w === 0 ? 1 : 0)); };
  // Good Friday is two days before Easter (Gregorian computus)
  const a = y % 19, b = Math.floor(y / 100), c = y % 100, h = (19 * a + b - Math.floor(b / 4) - Math.floor((b - Math.floor((b + 8) / 25) + 1) / 3) + 15) % 30;
  const l = (32 + 2 * (b % 4) + 2 * Math.floor(c / 4) - h - (c % 4)) % 7, k = h + l - 7 * Math.floor((a + 11 * h + 22 * l) / 451) + 114;
  const goodFriday = at(Math.floor(k / 31), (k % 31) + 1 - 2);
  const lastMay = at(5, 31 - ((at(5, 31).getUTCDay() + 6) % 7)), thanks = nth(11, 4, 4);
  const off = [nth(1, 1, 3), nth(2, 1, 3), goodFriday, lastMay, move(6, 19), move(7, 4), nth(9, 1, 1), thanks, move(12, 25)].map(key);
  // New Year's Day on a Saturday is not moved to the Friday before
  if (at(1, 1).getUTCDay() !== 6) off.push(key(move(1, 1)));
  if (off.includes(key(day))) return 'closed';
  const after = new Date(thanks); after.setUTCDate(after.getUTCDate() + 1);
  return [key(after), '12-24', '07-03'].includes(key(day)) ? 'half' : 'open';
}
export function marketSession() {
  const { y, m, d, h } = ny(), day = nyseDay(y, m, d), end = day === 'half' ? 13 : 16;
  if (day !== 'closed') {
    if (h >= 9.5 && h < end) return { key: 'open', label: day === 'half' ? 'Market open until 1 PM' : 'Market open' };
    if (h >= 4 && h < 9.5) return { key: 'pre', label: 'Pre-market' };
    if (h >= end && h < (day === 'half' ? 17 : 20)) return { key: 'after', label: 'After hours' };
  }
  return { key: 'closed', label: 'Market closed' };
}
export const nyDate = () => new Date().toLocaleDateString('en-CA', { timeZone: 'America/New_York' });
export const nyClock = () => new Date().toLocaleTimeString('en-US', { timeZone: 'America/New_York', hour: 'numeric', minute: '2-digit' });
