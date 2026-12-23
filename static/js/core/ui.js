import { html, render, on, $, twin } from './dom.js';
import { isNum } from './format.js';

const PATHS = {
  search: '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3"/>',
  bell: '<path d="M6 9a6 6 0 0112 0c0 5 2 6 2 6H4s2-1 2-6"/><path d="M10 20a2 2 0 004 0"/>',
  gear: '<path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>',
  moon: '<path d="M20 13A8 8 0 119 3a6 6 0 0011 10z"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5L19 19M19 5l-1.5 1.5M6.5 17.5L5 19"/>',
  calendar: '<rect x="3" y="5" width="18" height="16"/><path d="M3 10h18M8 2v5M16 2v5"/>',
  refresh: '<path d="M20 11a8 8 0 10-2 6"/><path d="M20 5v6h-6"/>',
  download: '<path d="M12 3v12M7 10l5 5 5-5M5 21h14"/>',
  upload: '<path d="M12 16V4M7 9l5-5 5 5M5 21h14"/>',
  print: '<path d="M7 9V3h10v6M7 17H4v-7h16v7h-3M7 14h10v7H7z"/>',
  chart: '<path d="M3 3v18h18"/><path d="M7 14l4-5 3 3 5-7"/>',
  rewind: '<path d="M4 12a8 8 0 102.5-5.8L4 8.5"/><path d="M4 3v5.5h5.5M12 8v4l3 2"/>',
  note: '<path d="M5 3h10l4 4v14H5z"/><path d="M8 11h8M8 15h6"/>',
  edit: '<path d="M4 20l1-5L16 4l4 4L9 19z"/>',
  minus: '<circle cx="12" cy="12" r="9"/><path d="M8 12h8"/>',
  close: '<path d="M5 5l14 14M19 5L5 19"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  watch: '<path d="M4 6h16M4 12h16M4 18h10"/>',
  market: '<path d="M3 3h8v11H3zM13 3h8v6h-8zM13 11h8v10h-8zM3 16h8v5H3z"/>',
  money: '<path d="M3 7h18v13H3zM3 7l3-4h12l3 4M16 13h2"/>',
  test: '<path d="M4 20V10M10 20V4M16 20v-7M21 20H2"/>',
  options: '<path d="M3 17h7l8-12M14 5h4v4"/><path d="M3 21h18"/>',
  scale: '<path d="M12 4v16M6 20h12M5 8h14M5 8l-2.5 6h5zM19 8l-2.5 6h5z"/>',
  phone: '<path d="M7 2h10v20H7zM11 19h2"/>',
};
export const icon = (name, size = 18) => {
  const s = html`<svg class="ico" width="${size}" height="${size}" viewBox="0 0 24 24" aria-hidden="true" focusable="false"></svg>`;
  s.s = s.s.replace('></svg>', `>${PATHS[name] || ''}</svg>`);
  return s;
};

// Loading, empty and error blocks
export const loading = (msg = 'Loading', lines = 3) => html`
  <div class="state state-loading" role="status"><p>${msg}</p>
    <div class="skeleton" aria-hidden="true">${Array.from({ length: lines }, () => html`<i></i>`)}</div></div>`;
export const empty = (title, text, actions) => html`<div class="state state-empty"><h3>${title}</h3><p>${text}</p>${actions ? html`<div class="row">${actions}</div>` : ''}</div>`;

const ERR_TITLE = {
  rate_limited: 'Yahoo is limiting requests', provider_down: 'The price provider is not answering',
  offline: 'The app is not reachable', timeout: 'That took too long', not_found: 'Nothing found', bad_input: 'That request cannot be used',
};
export const failed = (err, retry, attrs = {}) => html`
  <div class="state state-error" role="alert"><h3>${ERR_TITLE[err.code] || 'That did not work'}</h3><p>${err.message}</p>
  ${retry ? html`<div class="row"><button class="btn" data-click="${retry}" data-arg="${attrs.arg ?? ''}">Try again</button></div>` : ''}</div>`;
export const notice = (content, kind = '') => html`<div class="notice ${kind}">${content}</div>`;
export const warnings = (list) => (list?.length ? html`<ul class="notice warn-list">${list.map((w) => html`<li>${w}</li>`)}</ul>` : '');

// Buy is hollow, sell is solid, hold is plain. Same rule as the candles, so colour is never the only cue.
const SIGNAL = { BUY: ['buy', '▲', 'Buy'], SELL: ['sell', '▼', 'Sell'], HOLD: ['hold', '■', 'Hold'] };
export function signalBadge(sig, extra) {
  const [cls, glyph, word] = SIGNAL[sig] || ['hold', '', sig || 'None'];
  return html`<span class="sig sig-${cls}"><span aria-hidden="true">${glyph}</span> ${word}${extra != null && extra !== '' ? html` <span class="sig-n">${extra}</span>` : ''}</span>`;
}

// "Not capped" would be wrong for a short put: it stops hurting at $0, just very late
export const riskTag = (s) => { const [cls, text] = s.risk_type === 'defined' ? ['', 'Loss is capped'] : /unlimited/i.test(s.max_loss) ? ['tag-hot', 'No limit on losses'] : ['tag-hot', 'Loss can be very large']; return html`<span class="tag ${cls}">${text}</span>`; };

// Score on a sell-to-buy scale, 50 in the middle
export const scoreScale = (score) => (isNum(score) ? html`
  <div class="scale" role="img" aria-label="Score ${Math.round(score)} of 100, where 0 is strong sell, 50 is neutral and 100 is strong buy">
    <div class="scale-track"><i class="scale-mid"></i><i class="scale-pin" style="left:${Math.max(0, Math.min(100, score))}%"></i></div>
    <div class="scale-ends" aria-hidden="true"><span>Sell</span><span>Neutral</span><span>Buy</span></div>
  </div>` : '');

// A range with a zero line. The most honest picture this app has.
export function rangeBar({ low, high, point = null, fmt, min, max, label }) {
  if (!isNum(low) || !isNum(high)) return '';
  const span = Math.max(Math.abs(min ?? low), Math.abs(max ?? high), Math.abs(low), Math.abs(high), 1e-9) * 1.08;
  const at = (v) => ((v + span) / (2 * span)) * 100;
  const near = [low, high].some((v) => Math.abs(at(v) - 50) < 9);
  const crosses = low <= 0 && high >= 0;
  return html`<div class="range ${crosses ? 'range-null' : low > 0 ? 'range-pos' : 'range-neg'}" role="img" aria-label="${label}: from ${fmt(low)} to ${fmt(high)}">
    <div class="range-track"><i class="range-zero"></i><i class="range-bar" style="left:${at(low)}%;width:${at(high) - at(low)}%"></i>
      ${isNum(point) ? html`<i class="range-point" style="left:${at(point)}%"></i>` : ''}</div>
    <div class="range-ends" aria-hidden="true"><span style="left:${at(low)}%">${fmt(low)}</span>${near ? '' : html`<span class="range-0">0</span>`}<span style="left:${at(high)}%">${fmt(high)}</span></div></div>`;
}

export function toast(msg, kind = '') {
  let box = $('#toasts');
  if (!box) {
    box = document.createElement('div');
    box.id = 'toasts';
    box.setAttribute('role', 'status');
    box.setAttribute('aria-live', 'polite');
    if ('popover' in box) box.popover = 'manual';
    document.body.append(box);
  }
  const el = document.createElement('div');
  el.className = `toast ${kind}`;
  el.textContent = msg;
  box.append(el);
  // Re-open so it sits above any dialog
  try { box.hidePopover?.(); } catch { /* not open */ }
  try { box.showPopover?.(); } catch { /* unsupported */ }
  setTimeout(() => { el.remove(); if (!box.children.length) try { box.hidePopover?.(); } catch { /* fine */ } }, kind === 'error' ? 6000 : 3500);
}

// Dialogs use <dialog>, which gives the focus trap, Esc and focus return
export function dialog(id, { title, body, size = '', onClose, footer = '', head = '' }) {
  let d = document.getElementById(id);
  if (d) { d.onclose = null; if (d.open) d.close(); d.remove(); }
  d = document.createElement('dialog');
  d.id = id;
  d.className = `dlg ${size}`;
  d.setAttribute('aria-labelledby', `${id}-title`);
  render(d, html`<div class="dlg-box">
    <header class="dlg-head"><h2 id="${id}-title" tabindex="-1">${title}</h2>${head}
      <button type="button" class="btn-icon dlg-close" data-click="closeDialog" aria-label="Close">${icon('close')}</button></header>
    <div class="dlg-body">${body}</div>${footer}</div>`);
  document.body.append(d);
  let downOnBackdrop = false;
  const opened = performance.now();
  // The second half of a double click must not close what the first half opened
  d.addEventListener('pointerdown', (e) => { downOnBackdrop = e.target === d && performance.now() - opened > 500; });
  d.addEventListener('click', (e) => { if (e.target === d && downOnBackdrop) d.close(); });
  const opener = document.activeElement;
  d.onclose = () => { onClose?.(d); d.remove();
    // The page may have been redrawn while the dialog was open, so the opener can be a new element
    const back = opener?.isConnected ? opener : opener && twin(opener), top = [...document.querySelectorAll('dialog[open]')].at(-1);
    if (back && (!top || top.contains(back))) back.focus?.({ preventScroll: true });
  };
  d.showModal();
  if (!d.querySelector('[autofocus]')) $(`#${id}-title`, d)?.focus();
  return d;
}
export const closeDialog = (id) => document.getElementById(id)?.close();
on('click', { closeDialog: (el) => el.closest('dialog')?.close() });

// Enter presses whichever button has focus, and Cancel has it first
export function confirmDialog(message, { title = 'Please confirm', confirmText = 'Confirm', danger = true } = {}) {
  return new Promise((resolve) => {
    let answer = false;
    const d = dialog('confirm-dialog', {
      title, size: 'dlg-s', onClose: () => resolve(answer),
      body: html`<p>${message}</p><div class="dlg-foot"><button type="button" class="btn" id="confirm-cancel" autofocus>Cancel</button>
        <button type="button" class="btn ${danger ? 'btn-danger' : 'btn-main'}" id="confirm-ok">${confirmText}</button></div>`,
    });
    d.setAttribute('role', 'alertdialog');
    $('#confirm-ok', d).onclick = () => { answer = true; d.close(); };
    $('#confirm-cancel', d).onclick = () => d.close();
    $('#confirm-cancel', d).focus();
  });
}

// Tab strip with arrow keys. panes are shown by the caller.
export const tabs = (name, items, active, label) => html`<div class="tabs" role="tablist" aria-label="${label}" data-tabs="${name}">
  ${items.map(([k, text]) => html`<button type="button" role="tab" id="${name}-tab-${k}" aria-selected="${k === active ? 'true' : 'false'}" aria-controls="${name}-pane" tabindex="${k === active ? '0' : '-1'}" data-click="${name}" data-key="${k}">${text}</button>`)}</div>`;
export function selectTab(name, key) {
  document.querySelectorAll(`[data-tabs="${name}"] [role=tab]`).forEach((b) => {
    const yes = b.dataset.key === key;
    b.setAttribute('aria-selected', yes);
    b.tabIndex = yes ? 0 : -1;
  });
  document.getElementById(`${name}-pane`)?.setAttribute('aria-labelledby', `${name}-tab-${key}`);
}
document.addEventListener('keydown', (e) => {
  const t = e.target.closest?.('[role=tab]');
  if (!t || !['ArrowRight', 'ArrowLeft', 'Home', 'End'].includes(e.key)) return;
  e.preventDefault();
  const all = [...t.closest('[role=tablist]').querySelectorAll('[role=tab]')];
  const i = all.indexOf(t);
  const n = e.key === 'Home' ? 0 : e.key === 'End' ? all.length - 1 : (i + (e.key === 'ArrowRight' ? 1 : -1) + all.length) % all.length;
  all[n].focus();
  all[n].click();
});

// Segmented choice (pressed buttons)
export const segmented = (name, items, active, label) => html`<div class="seg" role="group" aria-label="${label}">
  ${items.map(([k, text]) => html`<button type="button" data-click="${name}" data-key="${k}" aria-pressed="${String(k) === String(active) ? 'true' : 'false'}">${text}</button>`)}</div>`;
export function press(el) { el.parentNode.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', b === el)); }

// Numbers behind a chart, for screen readers and anyone who wants them
export const dataTable = (summary, heads, rows) => html`<details class="data-table"><summary>${summary}</summary><div class="scroll-x" tabindex="0" role="region" aria-label="${summary}">
  <table class="tbl"><thead><tr>${heads.map((h) => html`<th scope="col">${h}</th>`)}</tr></thead><tbody>${rows.map((r) => html`<tr>${r.map((c) => html`<td>${c}</td>`)}</tr>`)}</tbody></table></div></details>`;

export async function busy(btn, text, fn) {
  const old = btn ? [...btn.childNodes].map((n) => n.cloneNode(true)) : null;
  if (btn) { btn.disabled = true; btn.textContent = text; }
  try { return await fn(); } finally { if (btn) { btn.disabled = false; btn.replaceChildren(...old); } }
}
