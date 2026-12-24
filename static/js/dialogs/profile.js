// The profile form, used in setup and in settings
import { api } from '../core/api.js';
import { $, $$, formValues, html, on, render } from '../core/dom.js';
import { S, emit, loadProfiles } from '../core/state.js';

import { term } from '../core/glossary.js';
import { busy, closeDialog, confirmDialog, dialog, toast } from '../core/ui.js';
import { QUIZ_QUESTIONS, matchList, rankPresets, runQuiz } from './quiz.js';

const W = [['ma_weight', 'Trend'], ['volume_weight', 'Volume'], ['rsi_weight', 'RSI'], ['momentum_weight', 'Momentum']];
const DEF = { name: 'My Profile', risk_tolerance: 'Moderate', horizon: 'Swing', ma_weight: 0.25, volume_weight: 0.25, rsi_weight: 0.25, momentum_weight: 0.25, rsi_overbought: 70, rsi_oversold: 30, max_trades_per_day: 3, volume_spike_threshold: 1.5, momentum_days: 10 };

// The picker's own presets and the ones from research. Two pairs differ only in capitals, so say which is which.
function allPresets() {
  const own = S.strategyPresets, taken = new Set(own.map((x) => x.name.toLowerCase()));
  return [...own, ...S.researchPresets.map((x) => ({ ...x.settings, ...x, name: taken.has(x.name.toLowerCase()) ? `${x.name} (research)` : x.name, type: 'Research', description: x.believes }))];
}
export const NONE_BETTER = 'No preset was reliably better than another.';

export function profileFields(profile) {
  const p = { ...DEF, ...profile };
  const radios = (name, list) => list.map((v) => html`<label class="pill"><input type="radio" name="${name}" value="${v}" ${p[name] === v ? 'checked' : ''}>${v}</label>`);
  const num = (id, label, min, max, step = 1) => html`<div class="field"><label for="pf-${id}">${label}</label><input id="pf-${id}" name="${id}" type="number" min="${min}" max="${max}" step="${step}" required value="${p[id]}"></div>`;
  return html`<div class="field"><label for="pf-preset">Start from a preset</label><select id="pf-preset" data-change="pfPreset"><option value="">Set it myself</option>${[['Short list', (x) => !x.like], ['More', (x) => x.like]].map(([label, ok]) => html`<optgroup label="${label}">${allPresets().filter(ok).map((x) => html`<option>${x.name}</option>`)}</optgroup>`)}</select><input type="hidden" name="preset_key" value="${p.preset_key || ''}">
      <p class="fine">The short list has one of each kind. Those under More score almost like one of them. How they did in the test played no part.</p>
      <p class="fine">Not sure? <button type="button" class="link" data-click="pfQuiz">Answer five questions</button> about how you like to trade.</p></div><div id="pf-info"></div>
    <div class="field"><label for="pf-name">Profile name</label><input id="pf-name" name="name" required maxlength="100" value="${p.name}"></div>
    <fieldset class="pills"><legend>How much risk suits you</legend>${radios('risk_tolerance', ['Conservative', 'Moderate', 'Aggressive'])}</fieldset>
    <fieldset class="pills"><legend>How long you usually hold</legend>${radios('horizon', ['Short-term', 'Swing', 'Long-term'])}</fieldset>
    <fieldset class="weights" id="pf-weights"><legend>How much each kind of evidence counts. They always add up to 100%.</legend>${W.map(([k, n]) => html`<label for="pf-${k}">${n}</label><input type="range" id="pf-${k}" name="${k}" min="0" max="100" value="${Math.round(p[k] * 100)}" data-input="pfWeight"><output for="pf-${k}" id="pf-${k}-v">${Math.round(p[k] * 100)}%</output>`)}</fieldset>
    <details class="more"><summary>Fine tuning</summary><div class="fields" style="margin-top:14px">${num('rsi_overbought', html`${term('rsi')} counts as high above`, 55, 95)}${num('rsi_oversold', html`${term('rsi')} counts as low below`, 5, 45)}${num('volume_spike_threshold', 'Busy day, times normal volume', 1.1, 10, 0.1)}${num('momentum_days', 'Short momentum, days', 3, 60)}${num('max_trades_per_day', 'Most trades a day', 1, 50)}</div><p class="fine" style="margin-top:8px">The trade limit and holding time are notes to yourself. The engine does not enforce them.</p></details>`;
}
export function readProfile(form) {
  const v = formValues(form), out = {};
  for (const k of Object.keys(DEF)) out[k] = v[k];
  W.forEach(([k]) => { out[k] = v[k] / 100; });
  out.preset_key = v.preset_key || null;
  return out;
}

// Moving one slider shares the rest among the others in their current proportions
function rebalance(el) {
  const form = el.form, cv = Number(el.value), rest = 100 - cv;
  const others = W.map(([k]) => form.elements[k]).filter((x) => x !== el), sum = others.reduce((a, x) => a + Number(x.value), 0);
  let given = 0;
  others.forEach((x, i) => { const v = i === others.length - 1 ? rest - given : sum ? Math.min(rest - given, Math.round((Number(x.value) / sum) * rest)) : Math.floor(rest / others.length); given += v; x.value = v; });
  W.forEach(([k]) => { $(`#pf-${k}-v`).textContent = `${form.elements[k].value}%`; });
}
function applyPreset(name) {
  const p = allPresets().find((x) => x.name === name), form = $('#pf-preset')?.form;
  if (!form) return;
  $('#pf-preset').value = p ? name : '';
  $('#pf-weights').disabled = !!p;
  form.elements.preset_key.value = p?.key || '';
  if (!p) { $('#pf-info').replaceChildren(); return; }
  W.forEach(([k]) => { form.elements[k].value = Math.round(p[k] * 100); $(`#pf-${k}-v`).textContent = `${Math.round(p[k] * 100)}%`; });
  ['rsi_overbought', 'rsi_oversold', 'max_trades_per_day', 'volume_spike_threshold', 'momentum_days'].forEach((k) => { form.elements[k].value = p[k]; });
  $$('[name=risk_tolerance], [name=horizon]', form).forEach((r) => { r.checked = r.value === p[r.name]; });
  if (['My Profile', 'New profile', ''].includes(form.elements.name.value)) form.elements.name.value = name;
  render('#pf-info', html`<div class="preset"><b>${p.name}</b> <span class="tag">${p.type}</span> ${p.complexity ? html`<span class="tag">${p.complexity}</span>` : ''}<p>${p.description}</p><p class="fine">${p.tested?.text} ${NONE_BETTER}${p.like ? ` Its scores are almost the same as ${p.like}'s.` : ''}</p><p><button type="button" class="btn btn-s" data-click="pfCustom">Customize</button> <span class="fine">The sliders are locked to the preset until you do.</span></p></div>`);
}
export function openStrategyQuiz(onPick) {
  const start = () => runQuiz($('#quiz-host'), QUIZ_QUESTIONS, (a) => {
    render('#quiz-host', S.strategyPresets.length ? html`<p>The three presets closest to your answers. That is about how you like to trade, not about better results. ${NONE_BETTER}</p>${matchList(rankPresets(a).slice(0, 3).map((r) => ({ ...S.strategyPresets.find((p) => p.name === r.name), ...r })), (r) => html`<button type="button" class="btn btn-main" data-pick="${r.name}">Load this preset</button>`)}<div class="dlg-foot"><button type="button" class="btn" data-again="1">Take it again</button><button type="button" class="btn" data-click="closeDialog">Close</button></div>` : html`<p>The presets could not be loaded. Reload the page and try again.</p>`);
    $$('[data-pick]', $('#quiz-host')).forEach((b) => { b.onclick = () => { closeDialog('strategy-quiz'); onPick(b.dataset.pick); }; });
    const again = $('[data-again]', $('#quiz-host'));
    if (again) again.onclick = start;
    $('#quiz-host [data-pick]')?.focus();
  });
  dialog('strategy-quiz', { title: 'Find a trading style', size: 'dlg-full', body: html`<div id="quiz-host"></div>` });
  start();
}

export function openProfile(p, preset) {
  dialog('profile-dialog', { title: p ? 'Edit profile' : 'New profile', size: 'dlg-full', body: html`<form class="form" data-submit="saveProfile" data-id="${p?.id ?? ''}">${profileFields(p || { name: 'New profile' })}<p class="field-error" role="alert"></p><div class="dlg-foot"><button type="button" class="btn" data-click="closeDialog">Cancel</button><button class="btn btn-main">Save profile</button></div></form>` });
  if (preset) applyPreset(preset);
}
on('change', { pfPreset: (el) => applyPreset(el.value) });
on('input', { pfWeight: rebalance });
on('click', {
  pfCustom: () => applyPreset(''),
  pfQuiz: () => openStrategyQuiz((n) => { applyPreset(n); toast(`${n} loaded.`, 'ok'); }),
  newProfile: () => openProfile(null), styleQuiz: () => openStrategyQuiz((n) => openProfile(null, n)),
  editProfile: (el) => openProfile(S.profiles.find((p) => p.id === Number(el.dataset.id))),
  useProfile: async (el) => { try { const r = await api.post(`/api/profiles/${el.dataset.id}/activate`); await loadProfiles(); emit('profile'); emit('rail'); toast(`${r.name || 'Profile'} is now active.`, 'ok'); } catch (e) { toast(e.message, 'error'); } },
  dropProfile: async (el) => {
    const p = S.profiles.find((x) => x.id === Number(el.dataset.id));
    if (!p || !await confirmDialog(`Delete the profile “${p.name}”?${p.is_active ? ' It is the active one, so signals will use the default settings.' : ''}`, { title: 'Delete profile', confirmText: 'Delete' })) return;
    try { await api.del(`/api/profiles/${p.id}`); await loadProfiles(); emit('profile'); emit('rail'); } catch (e) { toast(e.message, 'error'); }
  },
  usePreset: async (el) => {
    const p = S.researchPresets.find((x) => x.key === el.dataset.key);
    if (!await confirmDialog(`Create a profile from “${p.name}” and make it active?`, { title: 'Use this strategy', confirmText: 'Create and use', danger: false })) return;
    try { await api.post(`/api/profiles/from-preset/${encodeURIComponent(p.key)}`, { is_active: true }); await loadProfiles(); emit('profile'); emit('rail'); toast(`${p.name} is now active.`, 'ok'); } catch (e) { toast(e.message, 'error'); }
  },
});
on('submit', {
  saveProfile: (form) => busy($('.btn-main', form), 'Saving', async () => {
    try {
      const body = readProfile(form);
      if (form.dataset.id) await api.put(`/api/profiles/${form.dataset.id}`, body); else await api.post('/api/profiles', body);
      await loadProfiles();
      closeDialog('profile-dialog');
      emit('profile'); emit('rail');
      toast('Profile saved.', 'ok');
    } catch (e) { $('.field-error', form).textContent = e.message; }
  }),
});
