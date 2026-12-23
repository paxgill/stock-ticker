import { api } from './api.js';

export const S = {
  watchlist: [],
  profiles: [],
  activeProfile: null,
  portfolio: [],
  trades: [],
  quotes: {},
  first: {},            // price and change only, until the whole quotes are here. Never used for sums or saved.
  firstAt: null,
  details: {},          // earnings, 52-week range, short interest, pre/after-hours
  suggestions: null,    // null = not loaded yet
  suggestionsAt: 0,
  suggestionsFor: '',
  preferences: { interval: '300', density: 'compact' },
  strategyPresets: [],
  researchPresets: [],
  aiEnabled: false,
  tagFilter: null,
  alertEvents: [],
  triggered: new Set(),
  lastQuotes: null,     // ms timestamp of the oldest price on screen that isn't marked stale
  saved: false,         // showing the server's saved prices until the first refresh is done
  marketSummary: null,
  provider: { provider: 'ok', message: null, last_success: null },
  session: { auth_required: false, authenticated: true },
  view: 'dashboard',
};

export const listKey = () => S.watchlist.map((t) => t.symbol).join();
// key is the watchlist the signals were asked for, so a ticker added meanwhile is noticed
export const setSuggestions = (list, key) => { S.suggestions = list; S.suggestionsAt = Date.now(); S.suggestionsFor = key; };
export const suggestionsFresh = () => !!S.suggestions && S.suggestionsFor === listKey() && Date.now() - S.suggestionsAt < 900000;
export const find = (sym) => S.watchlist.find((t) => t.symbol === sym);
export const suggestionFor = (sym) => (S.suggestions || []).find((s) => s.symbol === sym);
// The server refuses a whole request if one symbol is malformed, so odd ones from old data are left out
export const validSymbol = (s) => /^[A-Z0-9^][A-Z0-9.\-=^]{0,11}$/.test(s);
export const cleanSymbol = (v) => String(v || '').trim().toUpperCase().replace(/[^A-Z0-9.\-^=]/g, '').slice(0, 16);

export async function loadWatchlist() { S.watchlist = await api.get('/api/watchlist'); }
export async function loadProfiles() {
  S.profiles = await api.get('/api/profiles');
  S.activeProfile = S.profiles.find((p) => p.is_active) || null;
}
export async function loadPreferences() { S.preferences = { ...S.preferences, ...await api.get('/api/preferences') }; }
export async function loadPortfolio() { S.portfolio = await api.get('/api/portfolio'); }
export async function loadTrades(filters = {}) {
  const q = new URLSearchParams(filters).toString();
  S.trades = await api.get('/api/trades' + (q ? `?${q}` : ''));
}

// Small publish/subscribe so views do not import each other
const subs = {};
export const listen = (ev, fn) => { (subs[ev] ||= new Set()).add(fn); };
export const emit = (ev, data) => { subs[ev]?.forEach((f) => f(data)); };

export const store = {
  get(key, fallback = null) {
    try { const v = localStorage.getItem(key); return v === null ? fallback : JSON.parse(v); } catch { return fallback; }
  },
  set(key, v) { try { localStorage.setItem(key, JSON.stringify(v)); } catch { /* private mode */ } },
};
