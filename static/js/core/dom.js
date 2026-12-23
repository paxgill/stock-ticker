// HTML building with escaping on by default, plus event delegation.
// Everything put into html`...` is escaped unless it is itself html`...`.

class Safe {
  constructor(s) { this.s = s; }
  toString() { return this.s; }
}

const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;', '`': '&#96;' };
export const esc = (v) => String(v).replace(/[&<>"'`]/g, (c) => ESC[c]);

function put(v) {
  if (v == null || v === false || v === true) return '';
  if (v instanceof Safe) return v.s;
  if (Array.isArray(v)) return v.map(put).join('');
  return esc(v);
}

export function html(strings, ...values) {
  let out = strings[0];
  for (let i = 0; i < values.length; i++) out += put(values[i]) + strings[i + 1];
  return new Safe(out);
}

// Only http(s) links are allowed out, anything else becomes '#'
export function safeUrl(u) {
  try {
    const url = new URL(String(u));
    return url.protocol === 'https:' || url.protocol === 'http:' ? url.href : '#';
  } catch { return '#'; }
}

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

export function render(target, content) {
  const el = typeof target === 'string' ? $(target) : target;
  if (!el) return null;
  if (!(content instanceof Safe) && !Array.isArray(content)) throw new TypeError('render() needs html`...`');
  const back = refocus(el);
  el.innerHTML = put(content);
  back?.();
  return el;
}

// A redraw replaces the element that has focus, which would throw keyboard users back to the top of
// the page. Remember what it was and focus its replacement.
export function twin(was, root = document) {
  const same = (x) => (was.id ? x.id === was.id : was.dataset?.click && x.className === was.className && Object.keys(was.dataset).every((k) => x.dataset[k] === was.dataset[k]));
  return $$(was.tagName, root).find(same);
}
function refocus(el) {
  const was = document.activeElement;
  if (!was || was === el || !el.contains(was)) return null;
  const same = (x) => x.tagName === was.tagName && (was.id ? x.id === was.id : was.dataset.click && Object.keys(was.dataset).every((k) => x.dataset[k] === was.dataset[k]));
  const at = [...el.querySelectorAll(was.tagName)].filter(same).indexOf(was);
  if (at < 0) return null;
  return () => { if (document.activeElement === document.body) [...el.querySelectorAll(was.tagName)].filter(same)[at]?.focus({ preventScroll: true }); };
}

// data-click="name", data-change="name", data-input="name", data-submit="name"
const handlers = { click: new Map(), change: new Map(), input: new Map(), submit: new Map() };

export function on(type, map) {
  for (const [name, fn] of Object.entries(map)) handlers[type].set(name, fn);
}

// Called when nothing handles an action yet, because its code may still be loading
let missing = null;
export const onMissing = (fn) => { missing = fn; };

for (const type of Object.keys(handlers)) {
  document.addEventListener(type, (e) => {
    const el = e.target.closest?.(`[data-${type}]`);
    if (!el) return;
    const name = el.dataset[type], fn = handlers[type].get(name);
    if (type === 'submit') e.preventDefault();
    if (fn) fn(el, e); else missing?.().then(() => handlers[type].get(name)?.(el, e), () => {});
  });
}

// Reads a form into an object. Empty numbers become null, so 0 stays 0.
export function formValues(form) {
  const out = {};
  for (const el of form.elements) {
    if (!el.name || el.disabled) continue;
    if (el.type === 'radio') { if (el.checked) out[el.name] = el.value; else if (!(el.name in out)) out[el.name] = null; }
    else if (el.type === 'checkbox') out[el.name] = el.checked;
    else if (el.type === 'number' || el.type === 'range') out[el.name] = el.value.trim() === '' ? null : Number(el.value);
    else out[el.name] = el.value.trim();
  }
  return out;
}

export function debounce(fn, ms) {
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}
