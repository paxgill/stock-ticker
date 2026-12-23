# PG Stock Analysis

A stock watchlist that scores each ticker BUY, HOLD or SELL and shows the math behind the score. Flask backend, plain JavaScript frontend, prices from Yahoo through yfinance. Data goes in SQLite, or Postgres if you set `DATABASE_URL`.

The signals are rules, not predictions. None of this is financial advice.

## Run it

You need Python 3.12 or newer.

```bash
pip install -r requirements.txt
python app.py
```

Open http://localhost:5000. No API keys needed. On a Mac, AirPlay may already use port 5000, so run `PORT=5050 python app.py` instead.

Only your own computer can open it. To reach it from your phone, set `HOST=0.0.0.0` and an `APP_PASSWORD`.

These environment variables are all optional:

| Variable | What it does |
|---|---|
| `HOST`, `PORT` | Where it listens. `127.0.0.1` and `5000` by default |
| `APP_PASSWORD` | Asks for a password. Set this if anyone else can reach the app |
| `DATABASE_URL` | Use Postgres instead of SQLite |
| `SEC_USER_AGENT` | Your name and email, like `Jane Doe jane@example.com`. Turns on company filings and better fundamentals from the SEC. It's free, they only want a contact |
| `FMP_API_KEY` | Fundamentals from Financial Modeling Prep. The free plan covers few companies |
| `FINNHUB_API_KEY` | News headlines |
| `ANTHROPIC_API_KEY` | Written summaries by Claude. This one costs money |
| `ANTHROPIC_MODEL` | Which Claude model to use. The cheapest one by default |
| `DISABLE_ALERT_ENGINE` | Turns off the background price alerts |

## How the signals work

1. `indicators.py` works out RSI, MACD, ADX, ATR, Bollinger %B, OBV slope and 12-1 momentum.
2. `signals.py` labels the ticker trending or ranging, and calm or volatile, from ADX and ATR%. The label changes how much each indicator counts.
3. Indicators are grouped into trend, momentum, volume and oscillator families. A BUY or SELL needs at least two families to agree, and a signal against the trend gets capped at HOLD.
4. Each signal comes with a stop based on ATR and a position size hint.

The score goes from 0 (most bearish) to 100 (most bullish). It isn't a probability.

## Checking whether they work

I wouldn't trust a signal just because it has a number on it, so there are three ways to check.

- **Backtest.** Replays the engine one day at a time, buys at the next open, takes costs out of every trade, and compares it to buying and holding. It shows a range for the results, not only one number.
- **Basket backtest.** Ranks a list of stocks by the past year's return each month and holds the top few. It's compared to holding the whole list equally, since you picked that list knowing how it turned out.
- **Scoreboard.** Compares past signals with what the price did 1, 5, 10 and 20 days later. 20-day returns overlap, so 100 days is really about 5 separate results. It counts them that way and says so when it can't tell a signal from luck, which is most of the time.

Things to know:

- Your watchlist is hand-picked, so every result leans toward stocks someone already liked.
- If you try ten settings and keep the best one, it will look better than it is.
- Prices are adjusted for splits and dividends.

## Also in here

- 15 options strategies with a payoff chart. Max gain, max loss and break-evens all come from the legs. Prices are Black-Scholes estimates, so check the real quotes
- "IV level" compares implied volatility with how much the stock moved this past year. Real IV rank needs option price history, and I couldn't find that for free
- Portfolio with beta, risk per holding and a bad-day estimate
- Trade journal with first-in-first-out P&L, for longs and shorts
- Price alerts that run on the server, with an optional webhook that works with Slack and Discord
- Sector heatmap, correlation of daily returns, ticker comparison
- Backup, restore and a full reset
- A desktop version (see [SETUP.md](SETUP.md))

## When Yahoo stops answering

Yahoo limits how often you can ask, and yfinance isn't an official API. When that happens the app stops asking for a while and shows the last prices with their age. Alerts skip any ticker without a recent price. Yahoo's data is for personal use, so don't put this on a public site.

## Code

`app.py` only starts things. The rest is in `pgstock/`: `market.py` is the only file that talks to Yahoo, `routes/` has the API, and the math files don't touch the network or the database.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

They run on made-up prices, so they work offline and never touch your data. `python tests/devserver.py` starts the app on the same made-up prices if you want to click around. The browser tests in `tests/ui` need Chrome and are skipped without it. `test_scoreboard.py` checks that a past signal doesn't change when future prices are added.
