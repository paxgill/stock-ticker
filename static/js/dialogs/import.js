import { api } from '../core/api.js';
import { $, html, on, render } from '../core/dom.js';
import { S, emit, loadWatchlist } from '../core/state.js';
import { busy, dialog, toast } from '../core/ui.js';
import { plural } from '../core/format.js';
import { refreshQuotes, startAutoRefresh } from '../refresh.js';

export function openImport(kind) {
  const wl = kind === 'watchlist';
  dialog('import-dialog', { title: wl ? 'Import a watchlist' : 'Import positions', size: 'dlg-full', body: html`<form class="form" data-submit="runImport" data-kind="${kind}">
    <p>${wl ? 'Paste tickers separated by commas, spaces or new lines.' : 'Paste one position per line: ticker, shares, price paid, date. The date is optional (YYYY-MM-DD).'}</p>
    <div class="field"><label for="csv-import-text">${wl ? 'Tickers' : 'Rows'}</label><textarea id="csv-import-text" rows="8" class="num" autofocus placeholder="${wl ? 'AAPL, MSFT, NVDA' : 'AAPL,10,150,2024-01-15\nMSFT,5,300'}"></textarea></div>
    <div class="row"><label class="btn btn-s" for="import-file">Choose a file</label><input id="import-file" class="sr" type="file" accept=".csv,.txt,text/csv,text/plain" data-change="importFile"></div>
    <div id="csv-import-result" aria-live="polite"></div><div class="dlg-foot"><button type="button" class="btn" data-click="closeDialog">Close</button><button class="btn btn-main">Import</button></div></form>` });
}
const WORDS = { added: 'added', exists: 'already on the list', invalid: 'not recognised' };
on('change', { importFile: async (el) => { const f = el.files[0]; if (f) $('#csv-import-text').value = (await f.text()).slice(0, 200000); el.value = ''; } });
on('submit', {
  runImport: (form) => busy($('.btn-main', form), 'Importing', async () => {
    const wl = form.dataset.kind === 'watchlist', text = $('#csv-import-text').value;
    if (!text.trim()) return;
    try {
      const r = await api.post(wl ? '/api/watchlist/import' : '/api/portfolio/import', { text }, { timeout: 180000 });
      render('#csv-import-result', html`<ul class="bul">${(r.results || []).map((x) => html`<li class="${x.status === 'added' ? 'up' : ''}"><b>${x.symbol || x.row}</b>: ${WORDS[x.status] || x.status}${x.reason ? html`. ${x.reason}` : ''}</li>`)}</ul>${r.results?.length ? '' : html`<p>Nothing to import.</p>`}`);
      if (!r.added) return;
      toast(`Imported ${plural(r.added, wl ? 'ticker' : 'position')}.`, 'ok');
      if (wl) { await loadWatchlist(); S.suggestions = null; emit('watchlist'); startAutoRefresh(); refreshQuotes({ quiet: true }); } else emit('portfolio');
    } catch (e) { render('#csv-import-result', html`<p class="field-error">${e.message}</p>`); }
  }),
});
