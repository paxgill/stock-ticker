import { api, seg } from '../core/api.js';
import { $, html, on, render } from '../core/dom.js';
import { S, find, loadProfiles } from '../core/state.js';
import { price } from '../core/format.js';
import { busy, icon, toast } from '../core/ui.js';
import { addTicker, removeTicker } from './dashboard.js';
import { profileFields, readProfile } from '../dialogs/profile.js';

const STEPS = ['Tickers', 'Alerts', 'Strategy', 'Refresh', 'Layout'];
const TIERS = ['Active Watch', 'Core Hold', 'Speculative'];
const QUICK = ['AAPL', 'TSLA', 'MSFT', 'NVDA', 'SPY', 'QQQ', 'AMZN', 'GOOGL'];
let step = 0, done = null, draft = null, prefs = { interval: '300', density: 'compact' };

export function showOnboarding(next) { step = 0; done = next; draft = null; document.body.classList.remove('has-shell'); draw(); }

function draw() {
  render('#app', html`<main class="setup" id="main" tabindex="-1"><div class="brand"><svg viewBox="0 0 64 64" width="32" height="32" aria-hidden="true"><rect x="5" y="5" width="54" height="54" rx="4" fill="none" stroke="currentColor" stroke-width="4"/><path d="M15 43l11-14 8 7 15-19" fill="none" stroke="currentColor" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round"/></svg><span>PG Stock Analysis</span></div><p class="setup-lede">Your own stock watchlist, with signals you can check. Free, and it runs on your machine.</p>
    <ol class="setup-steps">${STEPS.map((s, i) => html`<li ${i === step ? html`aria-current="step"` : ''} class="${i < step ? 'done' : ''}">${s}</li>`)}</ol>
    <form data-submit="obNext" id="ob-form" ${step === 0 ? html`novalidate` : ''}>${[tickers, alerts, strategy, refresh, layout][step]()}<div class="setup-nav">${step ? html`<button type="button" class="btn" data-click="obBack">Back</button>` : html`<button type="button" class="btn btn-main" data-click="obSkip" id="ob-skip" ${S.watchlist.length ? '' : 'hidden'}>Open the dashboard now</button>`}<button class="btn ${step ? 'btn-main' : ''}" id="ob-next" ${step === 0 && !S.watchlist.length ? 'disabled' : ''}>${step === 4 ? 'Open the dashboard' : step ? 'Next' : 'Set up alerts and settings'}</button></div></form></main>`);
  if (step === 0) chips();
}
const head = (h, p) => html`<h1>${h}</h1><p>${p}</p>`;
const tickers = () => html`${head('Which stocks do you follow?', 'Type a ticker and press Enter. You can add more later.')}<div class="setup-body"><div><div class="adder" style="max-width:420px"><label class="sr" for="ticker-input">Ticker</label><input id="ticker-input" class="sym-in" style="flex:1;width:auto" placeholder="AAPL" autocomplete="off" autocapitalize="characters" spellcheck="false" maxlength="16"><button type="button" class="btn" data-click="obAdd" id="ob-add">Add</button></div><p class="fine" id="ticker-status" role="status" style="min-height:1.5em;margin-top:6px"></p></div>
  <div class="row"><span class="lbl">Popular</span>${QUICK.map((s) => html`<button type="button" class="tag" data-click="obQuick" data-sym="${s}">${s}</button>`)}</div><div class="chips" id="ticker-chips"></div></div>`;
function chips() {
  render('#ticker-chips', html`${S.watchlist.map((t) => html`<div class="chip"><b>${t.symbol}</b><span class="chip-name">${t.name === t.symbol ? '' : t.name}</span><button type="button" class="tag" data-click="obTier" data-sym="${t.symbol}" title="Change the tier" aria-label="${t.symbol} tier: ${t.tier}. Change">${t.tier}</button><button type="button" class="btn-icon" data-click="obDrop" data-sym="${t.symbol}" aria-label="Remove ${t.symbol}">${icon('close', 16)}</button></div>`)}`);
  const n = $('#ob-next');
  n.disabled = !S.watchlist.length;
  $('#ob-skip').hidden = !S.watchlist.length;
}
const alerts = () => html`${head('Want to know when a price is reached?', 'Optional. Leave a price empty to skip it.')}<div class="setup-body">${S.watchlist.map((t) => html`<div class="alert-row"><b>${t.symbol}</b><select name="dir-${t.symbol}" aria-label="Direction for ${t.symbol}"><option value="above">Goes above</option><option value="below" ${t.alert_direction === 'below' ? 'selected' : ''}>Goes below</option></select><input name="price-${t.symbol}" type="number" step="any" min="0" placeholder="Price" aria-label="Price for ${t.symbol}" value="${t.alert_price ?? ''}"></div>`)}</div>`;
const strategy = () => html`${head('How should it weigh the evidence?', 'The starting values are fine. You can change them at any time in Settings.')}<div class="setup-body form">${profileFields(draft)}</div>`;
const opt = (name, v, b, t, extra = '') => html`<label><input type="radio" name="${name}" value="${v}" ${prefs[name] === v ? 'checked' : ''}><b>${b}</b>${t}${extra}</label>`;
const refresh = () => html`${head('How often should prices update?', 'Yahoo limits how often anyone can ask. Slower is safer for long watchlists.')}<div class="setup-body"><fieldset class="choice"><legend class="sr">Refresh interval</legend>${opt('interval', '60', '1 minute', 'For short lists')}${opt('interval', '300', '5 minutes', 'A good default')}${opt('interval', '900', '15 minutes', 'For long lists')}</fieldset></div>`;
const layout = () => html`${head('How should the dashboard look?', 'You can switch in Settings.')}<div class="setup-body"><fieldset class="choice"><legend class="sr">Layout</legend>${opt('density', 'compact', 'Cards', 'One card for each stock', html`<pre aria-hidden="true">AAPL      $189.30
RSI 58    ▲ +1.20%</pre>`)}${opt('density', 'expanded', 'List', 'Everything in rows', html`<pre aria-hidden="true">AAPL 189.30 +1.2% 58
MSFT 415.60 +0.4% 47</pre>`)}</fieldset></div>`;

function keep() {
  const f = $('#ob-form');
  if (step === 2) draft = readProfile(f);
  if (step === 3) prefs.interval = f.elements.interval.value;
  if (step === 4) prefs.density = f.elements.density.value;
}
async function add(sym) {
  const st = $('#ticker-status');
  if (find(sym.trim().toUpperCase())) { st.textContent = `${sym.toUpperCase()} is already on the list.`; return; }
  if (!sym.trim()) return;
  st.className = 'fine'; st.textContent = `Looking up ${sym.toUpperCase()}`;
  await busy($('#ob-add'), 'Checking', async () => {
    try { const t = await addTicker(sym); $('#ticker-input').value = ''; st.textContent = `${t.symbol} added${t.name && t.name !== t.symbol ? `: ${t.name}` : ''}${t.price ? `, ${price(t.price)}` : ''}.`; chips(); } catch (e) { st.className = 'fine down'; st.textContent = e.message; }
  });
}
// The Next button is disabled at first, and a disabled button stops Enter from submitting the form
document.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && e.target.id === 'ticker-input') { e.preventDefault(); add(e.target.value).then(() => $('#ticker-input')?.focus()); }
});
async function launch() {
  try {
    await api.post('/api/profiles', { ...draft, is_active: true });
    await api.put('/api/preferences', prefs);
    S.preferences = { ...S.preferences, ...prefs };
    await loadProfiles();
  } catch (e) { toast(e.message, 'error'); return; }
  done();
}
on('submit', {
  obNext: async (f) => {
    if (step === 0 && $('#ticker-input').value.trim()) { await add($('#ticker-input').value); if ($('#ticker-input').value) return; }
    if (step === 0 && !S.watchlist.length) return;
    if (step === 1) {
      try {
        for (const t of S.watchlist) {
          const price = Number(f.elements[`price-${t.symbol}`].value), dir = f.elements[`dir-${t.symbol}`].value, b = price > 0 ? { alert_direction: dir, alert_price: price } : { alert_direction: null, alert_price: null };
          if (b.alert_price !== (t.alert_price ?? null) || b.alert_direction !== (t.alert_direction ?? null)) { await api.put(`/api/watchlist/${seg(t.symbol)}`, b); Object.assign(t, b); }
        }
      } catch (e) { toast(e.message, 'error'); return; }
    }
    keep();
    if (step < 4) { step++; draw(); $('#main').focus({ preventScroll: true }); window.scrollTo(0, 0); } else await busy($('#ob-next'), 'Saving', launch);
  },
});
on('click', {
  obBack: () => { keep(); step--; draw(); $('#main').focus({ preventScroll: true }); },
  obSkip: () => done(),
  obAdd: () => add($('#ticker-input').value).then(() => $('#ticker-input')?.focus()),
  obQuick: (el) => { el.disabled = true; add(el.dataset.sym).finally(() => { el.disabled = false; }); },
  obDrop: async (el) => { try { await removeTicker(el.dataset.sym); chips(); } catch (e) { toast(e.message, 'error'); } },
  obTier: async (el) => { const t = find(el.dataset.sym), tier = TIERS[(TIERS.indexOf(t.tier) + 1) % 3]; try { await api.put(`/api/watchlist/${seg(t.symbol)}`, { tier }); t.tier = tier; chips(); $(`[data-click=obTier][data-sym="${CSS.escape(t.symbol)}"]`)?.focus(); } catch (e) { toast(e.message, 'error'); } },
});
