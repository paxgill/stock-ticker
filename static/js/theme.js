// Runs before the first paint so the page never flashes the wrong theme
(function () {
  var t = null;
  try { t = localStorage.getItem('pg_theme'); } catch { /* storage blocked */ }
  if (t !== 'light' && t !== 'dark') t = 'dark';
  document.documentElement.setAttribute('data-theme', t);
  // Ask for the data now instead of after all the code has loaded. api.js picks these up.
  if (document.documentElement.hasAttribute('data-locked')) return;
  window.early = {};
  ['/api/session', '/api/watchlist', '/api/quote/saved', '/api/preferences', '/api/profiles', '/api/portfolio', '/api/ai/status'].forEach(function (url) {
    window.early[url] = fetch(url, { headers: { 'X-Requested-With': 'pgstock' }, credentials: 'same-origin' }).catch(function () { return null; });
  });
}());
