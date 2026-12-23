// Shared bits for the optional Claude features
import { html, render } from './dom.js';
import { S } from './state.js';

// Escaped by html``, paragraphs kept
export const prose = (t) => String(t || '').split(/\n{2,}/).map((p) => html`<p>${p.split('\n').map((l, i) => (i ? html`<br>${l}` : l))}</p>`);
export const aiBlock = (inner, regen) => html`<div class="ai"><div class="ai-text">${inner}</div>
  <p class="ai-by">Written by Claude from the numbers above. It can be wrong.${regen ? html` <button type="button" class="link" data-click="${regen}" data-force="1">Write it again</button>` : ''}</p></div>`;
export const aiWait = (t = 'Claude is reading the numbers') => html`<p class="ai-wait" role="status">${t}</p>`;

export async function aiFill(target, call, regen, wait) {
  const el = typeof target === 'string' ? document.getElementById(target) : target;
  if (!el) return;
  if (!S.aiEnabled) { el.replaceChildren(); return; }
  render(el, aiWait(wait));
  try {
    const r = await call();
    if (!el.isConnected) return;
    if (!r.enabled) { el.replaceChildren(); return; }
    render(el, r.explanation ? aiBlock(prose(r.explanation), regen) : html`<p class="muted">No explanation came back. Try again later.</p>`);
  } catch (e) { if (el.isConnected) render(el, html`<p class="muted">Claude could not be reached. ${e.message}</p>`); }
}
