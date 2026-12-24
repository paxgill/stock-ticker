import { api, download, seg } from '../core/api.js';
import { $, html, on, render } from '../core/dom.js';
import { S, emit, find, listen, loadPreferences, store } from '../core/state.js';
import { ago, count, pct, plural } from '../core/format.js';
import { busy, closeDialog, confirmDialog, dialog, loading, selectTab, tabs, toast } from '../core/ui.js';
import { small } from '../core/charts.js';
import { startAutoRefresh } from '../refresh.js';
import { logout } from '../views/login.js';
import './profile.js';

const TABS = [['general', 'General'], ['profiles', 'Profiles'], ['alerts', 'Alerts'], ['data', 'Data'], ['status', 'Status']];
let tab = 'general';
export function openSettings(key = 'general') {
  dialog('settings-dialog', { title: 'Settings', size: 'dlg-full', body: html`${tabs('set', TABS, key, 'Settings')}<div id="set-pane" role="tabpanel"></div>` });
  pane(TABS.some(([k]) => k === key) ? key : 'general');
}
function pane(k) { tab = k; selectTab('set', k); render('#set-pane', { general, profiles, alerts, data, status }[k]()); if (k === 'status') loadStatusPane(); if (k === 'alerts') loadPreferences().then(() => { const i = $('#set-webhook'); if (i && document.activeElement !== i) i.value = S.preferences.alert_webhook || ''; }).catch(() => {}); }

const sel = (id, name, label, opts, cur) => html`<div class="setrow"><div><label for="${id}"><b>${label}</b></label></div><select id="${id}" data-change="setPref" data-pref="${name}" style="width:auto">${opts.map(([v, t]) => html`<option value="${v}" ${String(cur) === v ? 'selected' : ''}>${t}</option>`)}</select></div>`;
const general = () => html`${sel('settings-interval', 'interval', 'Refresh prices every', [['60', '1 minute'], ['300', '5 minutes'], ['900', '15 minutes']], S.preferences.interval)}
  ${sel('settings-density', 'density', 'Dashboard layout', [['compact', 'Cards'], ['expanded', 'List']], S.preferences.density)}
  <div class="setrow"><div><b>Theme</b><p>Ink navy or newsprint.</p></div><button type="button" class="btn" data-click="toggleTheme">Switch theme</button></div>
  <div class="setrow"><div><b>iPhone widget</b><p>A free home-screen widget through the Scriptable app.</p></div><button type="button" class="btn" data-click="openWidget">Set up</button></div>
  ${S.session.auth_required ? html`<div class="setrow"><div><b>Signed in</b><p>This copy has a password.</p></div><button type="button" class="btn" data-click="logout">Sign out</button></div>` : ''}`;

const research = (p) => { const w = p.weights || {}; return html`<div class="setrow"><div><b>${p.name}</b><p>${p.research}. ${p.risk_tolerance}, ${String(p.horizon).toLowerCase()}.</p><p>${p.tested?.text}${p.like ? ` Its scores are almost the same as ${p.like}'s.` : ''}</p><details class="more"><summary>What it believes</summary><p>${p.believes}</p><p>Trend ${pct((w.trend || 0) * 100, 0)}, momentum ${pct((w.momentum || 0) * 100, 0)}, volume ${pct((w.volume_flow || 0) * 100, 0)}, oscillator ${pct((w.oscillator || 0) * 100, 0)}.${p.requires_fundamentals ? ' Also needs company fundamentals.' : ''}</p></details></div><button type="button" class="btn btn-s" data-click="usePreset" data-key="${p.key}">Use this</button></div>`; };
function profiles() {
  const pname = (k) => S.researchPresets.find((p) => p.key === k)?.name || k;
  return html`<section>${S.profiles.length ? S.profiles.map((p) => html`<div class="setrow"><div><b>${p.name}</b> ${p.is_active ? html`<span class="tag tag-hot">Active</span>` : ''}<p>${p.risk_tolerance}, ${String(p.horizon).toLowerCase()}. Trend ${pct(p.ma_weight * 100, 0)}, volume ${pct(p.volume_weight * 100, 0)}, RSI ${pct(p.rsi_weight * 100, 0)}, momentum ${pct(p.momentum_weight * 100, 0)}.${p.preset_key ? ` Based on ${pname(p.preset_key)}.` : ''} ${p.tested ? `Tested as ${p.tested.preset}.` : 'Your own settings, not tested.'}</p></div><div class="row">${p.is_active ? '' : html`<button type="button" class="btn btn-s" data-click="useProfile" data-id="${p.id}">Use</button>`}<button type="button" class="btn btn-s" data-click="editProfile" data-id="${p.id}">Edit</button><button type="button" class="btn btn-s" data-click="dropProfile" data-id="${p.id}" aria-label="Delete ${p.name}">Delete</button></div></div>`) : html`<p class="muted">No profiles. Signals use the default settings until you make one.</p>`}</section>
    <div class="row" style="margin-top:16px"><button type="button" class="btn btn-main" data-click="newProfile">New profile</button><button type="button" class="btn" data-click="styleQuiz">Find my style</button></div>
    <section class="sec"><h3>Strategies from published research</h3><p class="fine" style="margin:4px 0 8px">Each follows a known style of research. None is endorsed by the people who wrote it. No preset was reliably better than another.</p>${S.researchPresets.filter((p) => !p.like).map(research)}<details class="more"><summary>More</summary>${S.researchPresets.filter((p) => p.like).map(research)}</details></section>`;
}
const alerts = () => html`<h3>Price alerts</h3>${S.watchlist.length ? S.watchlist.map((t) => html`<div class="alert-row" data-row="${t.symbol}"><b>${t.symbol}</b><select aria-label="Alert direction for ${t.symbol}" data-change="setAlert" data-sym="${t.symbol}"><option value="">No alert</option><option value="above" ${t.alert_direction === 'above' ? 'selected' : ''}>Goes above</option><option value="below" ${t.alert_direction === 'below' ? 'selected' : ''}>Goes below</option></select><input type="number" step="any" min="0" placeholder="Price" aria-label="Alert price for ${t.symbol}" data-change="setAlert" data-sym="${t.symbol}" value="${t.alert_price ?? ''}"></div>`) : html`<p class="muted">Add tickers first.</p>`}<p class="fine" style="margin-top:8px" id="alert-note" aria-live="polite">Changes save as you make them. Each alert fires at most once an hour.</p>
  <section class="sec"><h3>Send alerts to another app</h3><p style="margin:4px 0 12px">Paste a webhook address, for example from a Discord or Slack channel. The server posts each alert there, even when this page is closed.</p><form data-submit="saveWebhook" class="form"><div class="field"><label for="set-webhook">Webhook address</label><input id="set-webhook" name="url" type="url" inputmode="url" placeholder="https://" autocomplete="off" value="${S.preferences.alert_webhook || ''}"></div><p class="field-error" id="webhook-msg" role="status"></p><div class="row"><button class="btn btn-main">Save address</button><button type="button" class="btn" data-click="testWebhook">Send a test</button></div></form></section>`;
const data = () => html`<section><h3>Backup</h3><p style="margin:4px 0 12px">One file with your watchlist, portfolio, journal, profiles and settings.</p><button type="button" class="btn" data-click="backup">Download backup</button></section>
  <section class="sec"><h3>Restore</h3><form data-submit="restore" class="form" style="margin-top:8px"><div class="field"><label for="restore-input">Backup file</label><input id="restore-input" type="file" accept=".json,application/json" data-change="restoreFile"></div><div id="restore-info" aria-live="polite"></div></form></section>
  <section class="sec"><h3>Delete everything</h3><p style="margin:4px 0 12px">Clears the watchlist, portfolio, journal, profiles, alerts, signal history and settings on the server.</p><button type="button" class="btn btn-danger" data-click="resetAll">Reset all data</button></section>
  <section class="sec"><p class="fine">Data lives in a SQLite file in the data folder on the server. To use Postgres instead, set DATABASE_URL.</p></section>`;
const status = () => html`<div id="status-box">${loading('Checking', 2)}</div>`;
const time = (s) => { const t = Date.parse(s && /[zZ]|[+-]\d\d:?\d\d$/.test(s) ? s : `${s}Z`); return Number.isNaN(t) ? 'not yet' : ago(t); };
async function loadStatusPane() {
  const [p, h] = await Promise.all([api.get('/api/data-status').catch((e) => ({ provider: 'unknown', message: e.message })), api.get('/api/health').catch(() => null)]);
  if (tab !== 'status' || !$('#status-box')) return;
  const word = { ok: 'Working', rate_limited: 'Limiting requests', down: 'Not answering' }[p.provider] || 'Unknown';
  render('#status-box', html`<div class="setrow"><div><b>Yahoo Finance prices</b><p>${p.message || `Last good answer ${time(p.last_success)}.`}</p></div><span class="tag ${p.provider === 'ok' ? '' : 'tag-hot'}">${word}</span></div>
    <div class="setrow"><div><b>Database</b><p>${h ? (h.db ? 'Reading and writing.' : 'Not answering.') : 'The server did not answer.'}</p></div><span class="tag">${h?.db ? 'Working' : 'Problem'}</span></div>
    <div class="setrow"><div><b>Claude explanations</b><p>${S.aiEnabled ? 'A key is set on the server.' : 'Off. They are optional: set ANTHROPIC_API_KEY on the server to use them.'}</p></div><span class="tag">${S.aiEnabled ? 'On' : 'Off'}</span></div>
    <div class="setrow"><div><b>Version</b></div><span class="num">${h?.version || '—'}</span></div><p style="margin-top:14px"><button type="button" class="btn" data-click="set" data-key="status">Check again</button></p><p class="fine" style="margin-top:20px">Charts by <a href="https://plotly.com/javascript/" target="_blank" rel="noopener noreferrer">Plotly.js</a> (MIT). Besley, Libre Franklin and JetBrains Mono are under the SIL Open Font License.</p>`);
}

on('click', {
  openSettings: (el) => { closeDialog('alerts-dialog'); openSettings(el.dataset.tab || 'general'); },
  set: (el) => pane(el.dataset.key), logout: () => logout(),
  backup: () => download('/api/backup', `pg-stock-backup-${new Date().toISOString().slice(0, 10)}.json`).then(() => toast('Backup downloaded.', 'ok')).catch((e) => toast(e.message, 'error')),
  reloadPage: () => location.reload(),
  testWebhook: (el) => busy(el, 'Sending', async () => {
    const m = $('#webhook-msg'), typed = $('#set-webhook').value.trim();
    if (!typed) { m.textContent = 'Paste an address first.'; return; }
    try { const r = await api.post('/api/alerts/test-webhook', { url: typed }); m.textContent = r.ok ? 'Sent. Look for a test message in that app.' : `It did not arrive. ${r.error || ''}`; } catch (e) { m.textContent = e.message; }
  }),
  resetAll: async (el) => {
    if (!await confirmDialog('This deletes your watchlist, portfolio, journal, profiles, alerts, signal history and settings from the server. It cannot be undone. Download a backup first if you might want any of it.', { title: 'Reset all data', confirmText: 'Delete everything' })) return;
    await busy(el, 'Deleting', async () => {
      try {
        await api.post('/api/reset', { confirm: 'RESET' });
        navigator.serviceWorker?.controller?.postMessage('forget');
        Object.assign(S, { watchlist: [], portfolio: [], trades: [], profiles: [], activeProfile: null, quotes: {}, details: {}, suggestions: null, alertEvents: [], lastQuotes: null, preferences: { interval: '300', density: 'compact' }, tagFilter: null });
        S.triggered.clear();
        emit('watchlist');
        closeDialog('settings-dialog');
        emit('restart');
        toast('All data deleted.');
      } catch (e) { toast(e.message, 'error'); }
    });
  },
});
on('change', {
  setPref: async (el) => { const old = S.preferences[el.dataset.pref]; try { await api.put('/api/preferences', { [el.dataset.pref]: el.value }); S.preferences[el.dataset.pref] = el.value; if (el.dataset.pref === 'density' && small()) store.set('pg_phone_view', el.value === 'expanded' ? 'list' : 'cards'); startAutoRefresh(); emit('watchlist'); } catch (e) { el.value = old; toast(e.message, 'error'); } },
  setAlert: async (el) => {
    const row = el.closest('.alert-row'), dir = $('select', row).value || null, price = Number($('input', row).value), note = $('#alert-note');
    if (dir && !(price > 0)) { note.textContent = `Enter a price for ${el.dataset.sym} to turn its alert on.`; return; }
    try { const b = { alert_direction: dir, alert_price: dir ? price : null }; await api.put(`/api/watchlist/${seg(el.dataset.sym)}`, b); Object.assign(find(el.dataset.sym) || {}, b); S.triggered.delete(el.dataset.sym); note.textContent = dir ? `Saved: ${el.dataset.sym} ${dir} ${price}.` : `${el.dataset.sym} has no alert now.`; } catch (e) { note.textContent = e.message; }
  },
  restoreFile: async (el) => {
    const f = el.files[0];
    backup = null;
    if (!f) { $('#restore-info').replaceChildren(); return; }
    try { backup = JSON.parse(await f.text()); if (!backup || typeof backup !== 'object' || Array.isArray(backup) || !['watchlist', 'portfolio', 'trades', 'profiles'].some((k) => Array.isArray(backup[k]))) throw 0; } catch { backup = null; render('#restore-info', html`<p class="field-error">That is not a PG Stock Analysis backup file.</p>`); return; }
    const n = (k) => count(backup[k]?.length || 0);
    render('#restore-info', html`<p>In this file: ${n('watchlist')} tickers, ${n('portfolio')} positions, ${n('trades')} trades, ${n('profiles')} profiles.</p><fieldset class="choice" style="margin:14px 0"><legend class="lbl" style="margin-bottom:8px">What to do with what is already here</legend><label><input type="radio" name="mode" value="merge" checked><b>Merge</b>Keep what is here and add what is missing. Nothing is doubled.</label><label><input type="radio" name="mode" value="replace"><b>Replace</b>Delete what is here first, then load the file.</label></fieldset><button class="btn btn-main">Restore</button>`);
  },
});
let backup = null;
on('submit', {
  restore: async (form) => {
    if (!backup) return;
    const mode = form.elements.mode.value;
    if (mode === 'replace' && !await confirmDialog('Everything in the app now will be deleted and replaced by the backup. This cannot be undone.', { title: 'Replace all data', confirmText: 'Replace' })) return;
    await busy($('.btn-main', form), 'Restoring', async () => {
      try {
        const r = await api.post(`/api/restore?mode=${mode}`, backup);
        const n = Object.values(r.counts || {}).reduce((a, x) => a + (Number(x) || 0), 0);
        navigator.serviceWorker?.controller?.postMessage('forget');
        const sk = r.skipped || [];
        if (sk.length) render('#restore-info', html`<p>Restored ${plural(n, 'item')}. ${plural(sk.length, 'item')} could not be used:</p><ul class="bul">${sk.slice(0, 20).map((x) => html`<li>${typeof x === 'string' ? x : `${x.section || ''} ${x.item?.symbol || x.item?.name || (typeof x.item === 'string' ? x.item : '') || `row ${x.row}`}: ${x.reason || 'not valid'}`}</li>`)}</ul><button type="button" class="btn btn-main" data-click="reloadPage">Continue</button>`);
        else { toast(`Restored ${plural(n, 'item')}.`, 'ok'); setTimeout(() => location.reload(), 1200); }
      } catch (e) { render('#restore-info', html`<p class="field-error">${e.message}</p>`); }
    });
  },
  saveWebhook: (form) => busy($('.btn-main', form), 'Saving', async () => {
    const m = $('#webhook-msg'), url = form.url.value.trim();
    try { await api.put('/api/preferences', { alert_webhook: url }); S.preferences.alert_webhook = url; m.textContent = url ? 'Saved.' : 'Removed.'; } catch (e) { m.textContent = e.message; }
  }),
});
listen('profile', () => { if ($('#settings-dialog') && tab === 'profiles') render('#set-pane', profiles()); });
