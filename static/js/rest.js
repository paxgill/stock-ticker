// Everything but the dashboard, see core/later.js
import { on } from './core/dom.js';
import { registerView } from './shell.js';
import { openPalette, openShortcuts } from './dialogs/palette.js';
import * as signals from './views/signals.js';
import * as heatmap from './views/heatmap.js';
import * as correlation from './views/correlation.js';
import * as portfolio from './views/portfolio.js';
import * as journal from './views/journal.js';
import * as backtest from './views/backtest.js';
import * as scoreboard from './views/scoreboard.js';
import * as options from './views/options.js';
import './dialogs/alerts.js';
import './dialogs/settings.js';
import './dialogs/widget.js';

export { openChart } from './dialogs/chart.js';
export { openCompare } from './dialogs/compare.js';
export { openImport } from './dialogs/import.js';
export { openTicker } from './dialogs/ticker.js';
export { showLogin } from './views/login.js';
export { showOnboarding } from './views/onboarding.js';
export { openPalette, openShortcuts };

for (const [key, view] of Object.entries({ signals, heatmap, correlation, portfolio, journal, backtest, scoreboard, optsig: options })) registerView(key, view);
on('click', { openShortcuts: () => openShortcuts(), openPalette: () => openPalette() });
