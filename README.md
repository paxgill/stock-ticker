# PG Stock Analysis

A stock watchlist that scores each ticker BUY, HOLD or SELL and shows the math behind the score. Flask backend, plain JavaScript frontend, prices from yfinance. Data goes in SQLite, or Postgres if you set `DATABASE_URL`.

The signals are rules, not predictions, and none of this is financial advice.

## Run it

```bash
pip install -r requirements.txt
python app.py
```

Open http://localhost:5000. You don't need any API keys to start.

These environment variables turn on extras:

| Variable | What it does |
|---|---|
| `DATABASE_URL` | Use Postgres instead of SQLite |
| `FMP_API_KEY` | Fundamentals (growth, free cash flow, short interest) |
| `FINNHUB_API_KEY` | News feed |
| `ANTHROPIC_API_KEY` | Written summaries of signals, backtests and the trade journal |
| `DISABLE_ALERT_ENGINE` | Turn off the background price alert thread |

## How the signals work

1. `indicators.py` computes RSI, MACD, ADX, ATR, Bollinger %B, OBV slope and 12-1 momentum.
2. `analysis.py` labels the ticker trending or ranging, and calm or volatile, using ADX and ATR%. That label changes how much each indicator counts.
3. Indicators are grouped into trend, momentum, volume and oscillator families. A BUY or SELL needs at least two families to agree, and a signal against the trend gets capped at HOLD.
4. Each signal comes with an ATR-based stop and a position size hint.

## Checking whether they work

`backtest.py` replays the engine one day at a time, buys at the next open, and compares the result to buy-and-hold.

The scoreboard compares past signals with what the price did 1, 5, 10 and 20 days later. It reports hit rate and rank correlation (IC), and marks anything with fewer than 20 samples as noisy.

Known limits: the watchlist is hand-picked, so results are biased toward stocks someone already liked. Prices are split-adjusted.

## Also in here

- Options strategies with a questionnaire, Greeks and IV rank
- Portfolio tracking with FIFO realized P&L, and a trade journal
- Price alerts that run on the server, with an optional webhook
- Sector heatmap, correlation matrix and ticker comparison
- An Electron desktop wrapper (see [SETUP.md](SETUP.md))

## Tests

Each file in `tests/` runs on its own:

```bash
python tests/test_engine.py
```

`test_scoreboard.py` includes a check that signals for a past date don't change when future prices are added to the input.
