// Plain-language definitions. term('rsi') renders a word you can hover, focus or tap.
import { html, on } from './dom.js';

const DEFS = {
  rsi: ['RSI', 'Relative Strength Index. How one-sided the last 14 days of moves were, from 0 to 100. Under 30 is often called oversold, over 70 overbought. In a strong trend it can stay there for weeks.'],
  ma20: ['MA20', 'The average closing price of the last 20 days. Price above it means the last few weeks have been going up. Prices are adjusted for dividends, meaning older ones are lowered by what has been paid out since, so other sites may show a slightly higher number.'],
  ma50: ['MA50', 'The average closing price of the last 50 days, a common yardstick for the medium-term trend. Prices are adjusted for dividends, meaning older ones are lowered by what has been paid out since, so other sites may show a slightly higher number.'],
  ma200: ['MA200', 'The average closing price of the last 200 days, a common yardstick for the long-term trend. Prices are adjusted for dividends, meaning older ones are lowered by what has been paid out since, so other sites may show a slightly higher number. The gap is largest here.'],
  rvol: ['Relative volume', 'Today\u2019s trading volume divided by the usual volume. During the day, today is scaled up to a full day first. 2× means twice as busy as normal.'],
  volume: ['Volume', 'How many shares changed hands today.'],
  range52: ['52-week range', 'Where the price sits between its lowest and highest price of the past year.'],
  shortint: ['Short interest', 'The share of tradable stock that people have borrowed and sold, betting it will fall.'],
  score: ['Score', 'The engine\u2019s lean from 0 to 100. 50 is neutral. Higher leans buy, lower leans sell. It is not the chance of being right. In a test on 435 stocks, higher scores were not reliably followed by better returns over the next 20 days.'],
  regime: ['Market regime', 'Whether the stock is trending or moving sideways, and whether it is calm or jumpy. The engine trusts different indicators in each.'],
  adx: ['ADX', 'Average Directional Index. How strong the trend is, whichever way it points. Over 25 usually counts as trending.'],
  atr: ['ATR', 'Average True Range. The size of a typical daily move in dollars. ATR% is the same thing as a percent of the price.'],
  stop: ['Suggested stop', 'A price at which you would admit the idea is wrong and sell. It is set a couple of typical daily moves away.'],
  family: ['Signal family', 'A group of indicators that measure the same thing. Several agreeing families count for more than one loud indicator.'],
  cagr: ['Yearly return (CAGR)', 'The steady yearly growth rate that would give the same end result.'],
  volatility: ['Volatility', 'How much returns bounce around, scaled to a year. A volatility of 20% means a typical year lands within about 20 points of its average.'],
  sharpe: ['Sharpe ratio', 'Return earned per unit of bounce. Around 1 is good, and short tests exaggerate it. A cash rate of 0% is assumed.'],
  sortino: ['Sortino ratio', 'Like Sharpe, but only downward bounces count against it.'],
  calmar: ['Calmar ratio', 'Yearly return divided by the worst drop. Higher means less pain for the gain.'],
  drawdown: ['Drawdown', 'How far the value sits below its previous high. The worst one is what you would have had to sit through.'],
  psr: ['Chance the Sharpe is above zero', 'The Probabilistic Sharpe Ratio. It allows for short tests and lopsided returns. Under 95% is weak evidence. It does not correct for how many settings were tried.'],
  bootstrap: ['90% range', 'The test period is reshuffled in blocks many times and re-measured. Nine times in ten the result lands in this range. If the range includes zero, the test cannot tell skill from luck.'],
  profitfactor: ['Profit factor', 'Money made on winning trades divided by money lost on losing ones. Above 1 means the trades made money.'],
  hitrate: ['Hit rate', 'The share of trades or signals that ended in the right direction. It says nothing about how big the wins were.'],
  exposure: ['Time invested', 'The share of days the strategy held the stock. Cash earns 0% in this test.'],
  bps: ['Basis points', 'Hundredths of a percent. 10 basis points on a $1,000 trade is $1.'],
  ic: ['Rank IC', 'Information Coefficient. Whether higher scores were followed by higher returns. 1 is perfect, 0 is no link, below 0 is backwards. In practice even 0.05 is useful if it holds up.'],
  neff: ['Independent samples', 'Twenty-day returns measured on neighbouring days overlap almost completely, so 100 dates can be worth only about 5 separate ones.'],
  nextopen: ['Next-open return', 'The return if you bought at the next morning\u2019s open, since you could not have traded at the close the signal used.'],
  beta: ['Beta', 'How much something tends to move when the market moves 1%. A beta of 1.3 means about 1.3%.'],
  var: ['Bad-day loss', 'Value at Risk, 95%, one day. On 1 trading day in 20 you would expect to lose this much or more, going by the past year.'],
  effective: ['Effective holdings', 'How many equal-sized holdings would be this spread out. Ten stocks with 90% in one of them behave like about one.'],
  riskshare: ['Risk share', 'How much of the portfolio\u2019s bounce comes from this holding. It can be far larger than its share of the money.'],
  correlation: ['Correlation', 'Whether two stocks have their good and bad days together. 1 is always, 0 is no link, −1 is always opposite.'],
  voltarget: ['Volatility target', 'Holds less when the market gets jumpy, to keep the bounce near a chosen level. The rest sits in cash.'],
  turnover: ['Turnover', 'How much of the basket is replaced. 100% a month means everything is sold and rebought, and every trade costs money.'],
  survivorship: ['Survivorship bias', 'You chose these stocks knowing they did well enough to be worth watching. That makes any past test on them look better than it should.'],
  iv: ['Implied volatility (IV)', 'How big a move the option prices are bracing for, as a yearly percent. Higher IV means pricier options.'],
  ivr: ['IV level', 'Whether options look cheap or expensive, 0 to 100. It compares current IV with how much the stock really moved over the past year. A true IV rank needs a year of option prices, which nobody gives away for free.'],
  dte: ['Days to expiry', 'How many days until the option expires.'],
  pcr: ['Put/call ratio', 'Open puts divided by open calls. Above 1 means more puts, which can be hedging as easily as pessimism.'],
  maxpain: ['Max pain', 'The price at which all open options together would pay out the least. A curiosity, not a forecast.'],
  oi: ['Open interest', 'How many option contracts are currently open at this strike.'],
  itm: ['In the money', 'The option would be worth something if it expired right now.'],
  strike: ['Strike', 'The fixed price at which the option lets you buy or sell the stock.'],
  breakeven: ['Break-even', 'The stock price at expiry where the trade neither makes nor loses money.'],
  delta: ['Delta', 'How much the option\u2019s price changes when the stock moves $1.'],
  theta: ['Theta', 'What a day passing does to the trade. Positive theta earns from waiting.'],
  vega: ['Vega', 'What a rise in implied volatility does to the trade.'],
  gamma: ['Gamma', 'How fast delta itself changes. High gamma means the trade can turn quickly.'],
  ivcrush: ['IV crush', 'Options usually get cheaper right after earnings, because the surprise is over. You can be right about direction and still lose.'],
  fpe: ['Forward P/E', 'Price divided by next year\u2019s expected earnings per share.'],
  fcf: ['Free cash flow', 'Cash left from running the business after paying for buildings and equipment.'],
  margin: ['Profit margin', 'How much of each dollar of sales is left as profit.'],
  yoy: ['Year over year', 'Compared with the same quarter a year earlier, which removes seasonal swings.'],
  oscillator: ['MA50 minus MA200', 'The gap between the two averages. When it crosses zero the averages cross: upward is called a golden cross, downward a death cross.'],
  crossover: ['Golden and death cross', 'The 50-day average crossing above (golden) or below (death) the 200-day average. Well known, and only weakly predictive.'],
  fifo: ['First in, first out', 'Shares you bought first are treated as sold first when working out profit.'],
  costbasis: ['Cost basis', 'What you paid per share.'],
};

export function term(key, label) {
  const d = DEFS[key];
  if (!d) return label || key;
  return html`<button type="button" class="term" data-click="term" data-term="${key}">${label || d[0]}</button>`;
}
export const define = (key) => DEFS[key]?.[1] || '';

let pop = null, owner = null, timer = null;

function show(el) {
  const d = DEFS[el.dataset.term];
  if (!d) return;
  if (!pop) {
    pop = document.createElement('div');
    pop.id = 'term-pop';
    pop.className = 'term-pop';
    pop.setAttribute('role', 'tooltip');
    if ('popover' in pop) pop.popover = 'manual';
    document.body.append(pop);
  }
  hide();
  owner = el;
  const b = document.createElement('strong');
  b.textContent = d[0];
  pop.replaceChildren(b, document.createTextNode(d[1]));
  // Inside a dialog the tip has to be in the dialog, or it ends up behind it
  const host = el.closest('dialog') || document.body;
  if (pop.parentNode !== host) host.append(pop);
  pop.classList.add('on');
  pop.showPopover?.();
  el.setAttribute('aria-describedby', 'term-pop');
  const r = el.getBoundingClientRect(), p = pop.getBoundingClientRect();
  const left = Math.min(Math.max(8, r.left), innerWidth - p.width - 8);
  const below = r.bottom + 6 + p.height < innerHeight;
  pop.style.left = `${left}px`;
  pop.style.top = `${below ? r.bottom + 6 : Math.max(8, r.top - p.height - 6)}px`;
}
export function hide() {
  clearTimeout(timer);
  if (!owner) return;
  owner.removeAttribute('aria-describedby');
  owner = null;
  pop?.classList.remove('on');
  try { pop?.hidePopover?.(); } catch { /* already hidden */ }
}

on('click', { term: (el, e) => { e.stopPropagation(); e.preventDefault(); if (owner !== el) show(el); } });
document.addEventListener('pointerover', (e) => {
  if (e.pointerType === 'touch') return;
  const t = e.target.closest?.('.term');
  clearTimeout(timer);
  if (t) timer = setTimeout(() => show(t), 220);
  else if (owner && document.activeElement !== owner) hide();
});
document.addEventListener('focusin', (e) => { if (e.target.matches?.('.term:focus-visible')) show(e.target); else hide(); });
document.addEventListener('pointerdown', (e) => { if (!e.target.closest?.('.term, .term-pop')) hide(); });
document.addEventListener('scroll', hide, { capture: true, passive: true });
// Esc closes the tip first and leaves the dialog open
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && owner) { e.preventDefault(); e.stopPropagation(); hide(); } }, true);
