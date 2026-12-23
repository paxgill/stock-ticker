# PG Stock Analysis

A stock watchlist that scores each ticker BUY, HOLD or SELL and shows the math behind the score. Flask backend, plain JavaScript frontend, prices from Yahoo through yfinance. Data goes in SQLite, or Postgres if you set `DATABASE_URL`.

The signals are rules, not predictions. I tested them on 435 stocks and found [no measurable edge](#do-they-work). None of this is financial advice.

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

## Do they work?

Not that I can measure. I picked 500 US stocks at random, kept the ones that trade enough, and scored every day of 2019 to 2026. I wrote down the rules of the test and tuned nothing on those years. 435 stocks, about 700,000 scores.

| 20 trading days after | Result | 95% range |
|---|---|---|
| BUY, compared with all the stocks on the same day | +0.2% | -0.4% to +0.8% |
| SELL, compared the same way | -0.2% | -1.0% to +0.7% |
| Link between score and return (rank IC, 0 is none) | 0.015 | -0.012 to 0.042 |

Stocks went up 53% of the time after a score in the 70s, and 54% of the time after any score. Trading on the signals made about 5% a year after costs. It was in the market 41% of the time and I counted idle cash as earning nothing. An equal mix of the same stocks, rebalanced daily with no costs, made 20%. With interest on cash and the same amount invested, it's about 6.5% against 10.6%. The other 18 presets and three simpler rules I tried had no edge that survives counting how many I tried. The Signals page has the full table.

Two warnings about my own test. Companies that went bust aren't in Yahoo's data, which makes the 20% too high. A real edge of 0.6% over 20 days would be missed about half the time. It would take about 0.8% to be found four times in five, and more after counting every setting tried.

## Checking them yourself

There are three ways to check how they do on your own list.

- **Backtest.** Replays the engine one day at a time, buys at the next open, takes costs out of every trade, and compares it to buying and holding. It shows a range for the results, not only one number.
- **Basket backtest.** Ranks a list of stocks by the past year's return each month and holds the top few. It's compared to holding the whole list equally, since you picked that list knowing how it turned out.
- **Scoreboard.** Compares past signals with what the price did 1, 5, 10 and 20 days later. 20-day returns overlap, so 100 days is really about 5 separate results. It counts them that way and says so when it can't tell a signal from luck, which is most of the time.

Things to know:

- Your watchlist is hand-picked, so every result leans toward stocks someone already liked.
- If you try ten settings and keep the best one, it will look better than it is.
- Prices are adjusted for splits and dividends, so moving averages can sit a little below what other sites show for stocks that pay a lot. The 52-week range isn't adjusted for dividends.
- During the day, today's volume is scaled up to a full day. In a test on 24 stocks that cut the signals that differ from the closing one from 5% to 2% at 12:30.

## Also in here

- 15 options strategies with a payoff chart. Max gain, max loss and break-evens all come from the legs. Strikes are ones that exist, and prices are halfway between the last bid and ask
- "IV level" compares implied volatility with how much the stock moved this past year. Real IV rank needs option price history, and I couldn't find that for free
- Portfolio with beta, risk per holding and a bad-day estimate. Foreign stocks are converted to dollars at today's rate
- Trade journal with first-in-first-out P&L, for longs and shorts
- Price alerts that run on the server, with an optional webhook that works with Slack and Discord
- Sector heatmap, correlation of daily returns, ticker comparison
- Backup, restore and a full reset
- A desktop version (see [SETUP.md](SETUP.md))

## When Yahoo stops answering

Yahoo limits how often you can ask, and yfinance isn't an official API. When that happens the app stops asking for a while and shows the last prices with their age. Alerts skip any ticker without a recent price.

Yahoo also leaves out whole days sometimes. On December 23, 2026 the day before was missing for every US stock, so NVDA looked down 4.8% when it was down 0.3%. Changes now come from Yahoo's own figure, and a missing day is rebuilt from that and the hourly prices. If it can't be, the page says which day is missing.

Yahoo's data is for personal use, so don't put this on a public site.

## Code

`app.py` only starts things. The rest is in `pgstock/`: `market.py` is the only file that talks to Yahoo, `routes/` has the API, and the math files don't touch the network or the database.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

They run on made-up prices, so they work offline and never touch your data. `python tests/devserver.py` starts the app on the same made-up prices if you want to click around. The browser tests in `tests/ui` need Chrome and are skipped without it. `test_scoreboard.py` checks that a past signal doesn't change when future prices are added.
