// Runs before the first paint so the page never flashes the wrong theme
(function () {
  var t = null;
  try { t = localStorage.getItem('pg_theme'); } catch { /* storage blocked */ }
  if (t !== 'light' && t !== 'dark') t = 'dark';
  document.documentElement.setAttribute('data-theme', t);
}());
