// The iPhone widget script, with this server's address and tickers filled in
export function scriptable(baseUrl, syms) {
  return `// ▣ PG Stock Analysis — Scriptable iOS Widget
// Paste into Scriptable app, name it "StockTicker"
// Update BASE_URL to your server's local IP

const BASE_URL = ${JSON.stringify(baseUrl)};
const TICKERS = ${JSON.stringify(syms)};
// Only needed if the server has APP_PASSWORD set
const PASSWORD = "";
const HEADERS = { "Content-Type": "application/json", "X-Requested-With": "pgstock" };
if (PASSWORD) HEADERS.Authorization = "Bearer " + PASSWORD;

async function fetchData() {
  // Fetch quotes
  const quotesReq = new Request(BASE_URL + "/api/quote");
  quotesReq.method = "POST";
  quotesReq.headers = HEADERS;
  quotesReq.body = JSON.stringify({ tickers: TICKERS });

  // Fetch suggestions
  const sugReq = new Request(BASE_URL + "/api/suggestions");
  sugReq.headers = HEADERS;

  // Fetch portfolio summary
  const portReq = new Request(BASE_URL + "/api/portfolio");
  portReq.headers = HEADERS;

  const [quotes, suggestions, portfolio] = await Promise.all([
    quotesReq.loadJSON().catch(() => ({})),
    sugReq.loadJSON().catch(() => []),
    portReq.loadJSON().catch(() => []),
  ]);

  return { quotes, suggestions, portfolio };
}

const widget = new ListWidget();
widget.backgroundColor = new Color("#0D1420");
widget.setPadding(12, 14, 10, 14);
widget.refreshAfterDate = new Date(Date.now() + 15 * 60 * 1000);
widget.url = BASE_URL;

const isSmall = config.widgetFamily === "small";
const maxTickers = isSmall ? 3 : 6;

try {
  const { quotes, suggestions, portfolio } = await fetchData();

  // Header
  const header = widget.addStack();
  header.layoutHorizontally();
  const logo = header.addText("▣ PG Stock Analysis");
  logo.textColor = new Color("#E8A33D");
  logo.font = Font.boldMonospacedSystemFont(10);
  header.addSpacer();
  const ts = header.addText(new Date().toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'}));
  ts.textColor = new Color("#5a5a6e");
  ts.font = Font.mediumMonospacedSystemFont(9);

  widget.addSpacer(4);

  // Portfolio summary (medium widget only)
  if (!isSmall && portfolio.length > 0) {
    const portReq2 = new Request(BASE_URL + "/api/portfolio/summary");
    portReq2.method = "POST";
    portReq2.headers = HEADERS;
    portReq2.body = JSON.stringify({ quotes });
    const summary = await portReq2.loadJSON().catch(() => null);
    if (summary) {
      const portRow = widget.addStack();
      portRow.layoutHorizontally();
      const valText = portRow.addText("Portfolio $" + summary.total_value.toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2}));
      valText.textColor = new Color("#9898a8");
      valText.font = Font.mediumMonospacedSystemFont(9);
      portRow.addSpacer();
      const dayText = portRow.addText((summary.day_gain >= 0 ? "+$" : "-$") + Math.abs(summary.day_gain).toFixed(2));
      dayText.textColor = summary.day_gain >= 0 ? new Color("#00e676") : new Color("#ff5252");
      dayText.font = Font.mediumMonospacedSystemFont(9);
      widget.addSpacer(3);
    }
  }

  // Top signal
  const topSignal = suggestions.find(s => s.signal === "BUY" || s.signal === "SELL");
  if (topSignal) {
    const sigRow = widget.addStack();
    sigRow.layoutHorizontally();
    const sigIcon = topSignal.signal === "BUY" ? "▲" : topSignal.signal === "SELL" ? "▼" : "■";
    const sigText = sigRow.addText(sigIcon + " " + topSignal.symbol + " " + topSignal.signal + " " + "score " + Math.round(topSignal.confidence));
    sigText.textColor = topSignal.signal === "BUY" ? new Color("#2fbf71") : new Color("#e5484d");
    sigText.font = Font.mediumMonospacedSystemFont(9);
    // Regime badge on the top-signal line
    const regime = topSignal.regime && topSignal.regime.label;
    if (regime && regime !== "Undetermined") {
      sigRow.addSpacer(6);
      const regText = sigRow.addText(regime);
      regText.textColor = new Color("#9aa3b0");
      regText.font = Font.regularMonospacedSystemFont(8);
    }
    widget.addSpacer(4);
  }

  // Tickers
  const display = TICKERS.slice(0, maxTickers);
  for (const sym of display) {
    const q = quotes[sym];
    const row = widget.addStack();
    row.layoutHorizontally();
    row.centerAlignContent();

    if (!q || q.error) {
      const t = row.addText(sym + "  no price");
      t.textColor = Color.red();
      t.font = Font.mediumMonospacedSystemFont(11);
      widget.addSpacer(2);
      continue;
    }

    const isUp = q.pct_change >= 0;
    const color = isUp ? new Color("#00e676") : new Color("#ff5252");

    const symText = row.addText(sym.padEnd(5));
    symText.textColor = new Color("#e2e2e8");
    symText.font = Font.boldMonospacedSystemFont(12);

    row.addSpacer();

    const priceText = row.addText("$" + q.price.toFixed(2));
    priceText.textColor = color;
    priceText.font = Font.mediumMonospacedSystemFont(11);

    row.addSpacer(4);

    const pctText = row.addText((isUp ? "+" : "") + q.pct_change.toFixed(1) + "%");
    pctText.textColor = color;
    pctText.font = Font.mediumMonospacedSystemFont(10);

    widget.addSpacer(2);
  }
} catch(e) {
  const errText = widget.addText("⚠ " + e.message);
  errText.textColor = Color.red();
  errText.font = Font.mediumMonospacedSystemFont(11);
}

Script.setWidget(widget);
Script.complete();
`;
}
