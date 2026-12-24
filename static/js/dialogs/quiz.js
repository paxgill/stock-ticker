// One quiz runner for both questionnaires. It is a plain form of radio buttons, so arrow keys
// and Enter work by themselves and only while the quiz has focus.
import { $, html, on, render } from '../core/dom.js';
import { S } from '../core/state.js';
import { riskTag } from '../core/ui.js';
import { OPT_QUIZ_QUESTIONS, QUIZ_MAX_SCORES, QUIZ_QUESTIONS, QUIZ_SCORING } from '../data/quizzes.js';
import { OPTIONS_STRATEGIES } from '../data/options_strategies.js';

const runs = new WeakMap();

export function runQuiz(host, questions, onDone) {
  runs.set(host, { questions, onDone, step: 0, answers: questions.map(() => null) });
  host.dataset.quizHost = '1';
  question(host);
}
function question(host) {
  const r = runs.get(host), q = r.questions[r.step], n = r.questions.length;
  render(host, html`<form data-submit="quizNext"><fieldset class="quiz"><legend>${q.q}</legend><progress max="${n}" value="${r.step + 1}" aria-label="Question ${r.step + 1} of ${n}"></progress><p class="fine">Question ${r.step + 1} of ${n}. ${q.hint || ''}</p>
    <div class="quiz-opts">${q.options.map((o) => html`<label class="quiz-opt"><input type="radio" name="a" value="${o.id}" required ${r.answers[r.step] === o.id ? 'checked' : ''}><span>${o.text}</span></label>`)}</div></fieldset>
    <div class="dlg-foot" style="justify-content:space-between">${r.step ? html`<button type="button" class="btn" data-click="quizBack">Back</button>` : html`<span></span>`}<button class="btn btn-main">${r.step === n - 1 ? 'See matches' : 'Next'}</button></div></form>`);
  ($('input:checked', host) || $('input', host)).focus({ preventScroll: true });
}
on('submit', {
  quizNext: (form) => {
    const host = form.closest('[data-quiz-host]'), r = runs.get(host), v = form.elements.a.value;
    if (!v) return;
    r.answers[r.step] = v;
    if (r.step < r.questions.length - 1) { r.step++; question(host); } else r.onDone(r.answers);
  },
});
on('click', { quizBack: (el) => { const host = el.closest('[data-quiz-host]'), r = runs.get(host); if (r.step) { r.step--; question(host); } } });

// Trading style, 5 questions
export { OPT_QUIZ_QUESTIONS, QUIZ_QUESTIONS };
export function rankPresets(answers) {
  const score = Object.fromEntries(S.strategyPresets.map((p) => [p.name, 0]));
  answers.forEach((a, i) => Object.entries(QUIZ_SCORING[i]?.[a] || {}).forEach(([n, p]) => { if (n in score) score[n] += p; }));
  return Object.entries(score).map(([name, s]) => ({ name, score: s, match: Math.min(99, Math.round((s / (QUIZ_MAX_SCORES[name] || 1)) * 100)) }))
    .sort((a, b) => b.match - a.match || b.score - a.score);
}

// Options, 7 questions. direction .35, IV .30, capital .20, goal and greeks .15. Breaking a hard rule scores 0.
export function rankOptions([q1, q2, q3, q4, q5, q6, q7]) {
  const view = { a: 'bullish', b: 'bullish', c: 'neutral', d: 'bearish', e: 'bearish' }[q1] || 'neutral';
  const strong = q1 === 'a' || q1 === 'e';
  const cap = { a: 'cap_low', b: 'cap_low_med', c: 'cap_med', d: 'cap_high' }[q2] || 'cap_med';
  const risk = { a: 'defined_only', b: 'defined_wide', c: 'undefined' }[q3] || 'defined_only';
  const iv = { a: 'low', b: 'high', c: 'crush' }[q4] || 'low';
  const horizon = { a: 'intraday', b: 'swing', c: 'long_term' }[q5] || 'swing';
  const goal = { a: 'income', b: 'growth', c: 'hedging', d: 'acquiring_stock' }[q6] || 'income';
  const greek = { a: 'theta', b: 'delta', c: 'vega', d: 'negative_vega' }[q7] || 'theta';
  const CAP = { cap_low: { low: 1, medium: 0.45, high: 0 }, cap_low_med: { low: 1, medium: 0.9, high: 0.25 }, cap_med: { low: 1, medium: 1, high: 0.6 }, cap_high: { low: 1, medium: 1, high: 1 } };
  return OPTIONS_STRATEGIES.map((s) => {
    if (risk === 'defined_only' && (s.risk_type === 'undefined' || s.margin_required)) return { ...s, score: 0, match: 0 };
    if (s.capital_tier === 'high' && cap === 'cap_low') return { ...s, score: 0, match: 0 };
    let dir = s.compatible_views.includes(view) ? (strong ? 1 : 0.88) : s.compatible_views.length >= 3 ? 0.5 : 0.08;
    if (strong && s.type === 'Directional') dir = Math.min(1, dir + 0.1);
    let ivm;
    if (iv === 'low') ivm = s.iv_regime === 'low' ? 1 : s.iv_regime === 'any' ? 0.6 : 0.15;
    else if (iv === 'high') ivm = s.iv_regime === 'high' ? (s.ivr_min != null ? 1 : 0.85) : s.iv_regime === 'any' ? 0.55 : 0.15;
    else ivm = s.iv_regime === 'high' ? (s.earnings_play ? 1 : 0.8) : s.iv_regime === 'any' ? 0.45 : 0.1;
    const capital = CAP[cap][s.capital_tier] ?? 0.5;
    const og = ((s.compatible_objectives.includes(goal) ? 1 : 0.08) + (s.compatible_greeks_pref.includes(greek) ? 1 : 0.12)) / 2;
    const raw = (dir * 0.35 + ivm * 0.3 + capital * 0.2 + og * 0.15) * (s.compatible_horizons.includes(horizon) ? 1 : 0.82);
    return { ...s, score: raw, match: Math.min(99, Math.round(raw * 100)) };
  }).sort((a, b) => b.match - a.match || b.score - a.score);
}
export const matchList = (list, button) => html`${list.map((r) => html`<article class="match"><header><h3>${r.name}</h3><span class="tag">${r.type}</span>${r.risk_type ? riskTag(r) : r.complexity ? html`<span class="tag">${r.complexity}</span>` : ''}<span class="fine">Fits ${r.match}% of your answers</span></header><p>${r.description}</p>${r.tested ? html`<p class="fine">${r.tested.text}</p>` : ''}${button(r)}</article>`)}`;
