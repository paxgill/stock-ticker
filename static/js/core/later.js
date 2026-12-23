// The pages and dialogs the first screen doesn't need. They load right after it, or as soon as
// something asks for one.
import { api } from './api.js';
import { S } from './state.js';

let loading = null, lists = null;
export const code = () => (loading ||= import('../rest.js').catch((e) => { loading = null; throw e; }));

// The strategy lists only those pages use. Without them the pages still work, so an error waits for the next try.
const presets = () => (lists ||= Promise.all([
  api.get('/api/strategies/presets').then((r) => { S.strategyPresets = r.strategies || []; }),
  api.get('/api/presets').then((r) => { S.researchPresets = r; }),
]).catch(() => { lists = null; }));
export const rest = () => Promise.all([code(), presets()]).then(([pages]) => pages);
