import { $, html, on, render } from '../core/dom.js';
import { S } from '../core/state.js';
import { dialog, selectTab, tabs, toast } from '../core/ui.js';
import { scriptable } from '../data/scriptable.js';

const code = () => scriptable(location.origin, S.watchlist.map((t) => t.symbol));
function pane(k) {
  selectTab('wg', k);
  render('#wg-pane', k === 'script' ? html`<div class="row" style="margin-bottom:12px"><button type="button" class="btn btn-main" data-click="copyScript">Copy script</button><span class="fine">Filled in with your tickers and this server’s address.</span></div><pre class="code" id="widget-code" tabindex="0">${code()}</pre>`
    : html`<ol class="steps">${[['Install Scriptable', html`Get <a href="https://apps.apple.com/app/scriptable/id1405459188" target="_blank" rel="noopener noreferrer">Scriptable</a> from the App Store. It is free.`], ['Make a new script', 'Open Scriptable, tap the plus sign and name the script StockTicker.'], ['Paste', 'Copy the script from the first tab and paste it in.'], ['Check the address', 'BASE_URL at the top has to be an address your phone can reach. A computer at home needs its network address, such as http://192.168.1.20:5000, not localhost.'], ['Add the widget', 'Hold down on the home screen, add a small or medium Scriptable widget and choose StockTicker.']].map(([a, b]) => html`<li><div><b>${a}</b>${b}</div></li>`)}</ol>
      ${S.session.auth_required ? html`<p class="notice warn" style="margin-top:18px">This server has a password. Type it between the quotes after PASSWORD near the top of the script, on your phone.</p>` : ''}`);
}
on('click', {
  openWidget: () => { dialog('widget-dialog', { title: 'iPhone widget', size: 'dlg-full', body: html`${tabs('wg', [['script', 'Script'], ['setup', 'Setup']], 'script', 'Widget')}<div id="wg-pane" role="tabpanel"></div>` }); pane('script'); },
  wg: (el) => pane(el.dataset.key),
  copyScript: async () => {
    try { await navigator.clipboard.writeText(code()); } catch {
      // No clipboard on plain http, so select it for the person instead
      getSelection().selectAllChildren($('#widget-code'));
      if (!document.execCommand('copy')) { toast('Press Ctrl or Cmd and C to copy the selected script.'); return; }
    }
    toast('Script copied.', 'ok');
  },
});
