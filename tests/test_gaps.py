"""Days that Yahoo leaves out. The shapes and numbers are what it really sent on 22 and 23 December 2026."""
from datetime import date

import fake_yahoo
import pandas as pd
import pytest
from test_performance import later

from pgstock import gaps, market
from pgstock.indicators import wilder_rsi

NY, D21, D22, D23 = "America/New_York", date(2026, 12, 21), date(2026, 12, 22), date(2026, 12, 23)
NVDA = {"2026-12-17": 137.77, "2026-12-18": 141.22, "2026-12-21": 141.44}


def daily(closes, tz=NY, factor=None, dividends=None):
    index = pd.DatetimeIndex([pd.Timestamp(d, tz=tz) for d in closes])
    c = pd.Series(list(closes.values()), index=index, dtype=float)
    f = pd.Series(factor or [1.0] * len(c), index=index)
    df = pd.DataFrame({"Open": c, "High": c + 1, "Low": c - 1, "Close": c, "Adj Close": c * f, "Volume": 100e6}, index=index)
    df["Dividends"] = pd.Series(dividends or [0.0] * len(c), index=index)
    return df.assign(**{"Stock Splits": 0.0})


def meta(price, pct, when, kind="EQUITY", tz=NY, **more):
    return {"symbol": "NVDA", "instrumentType": kind, "exchangeTimezoneName": tz, "regularMarketPrice": price,
            "regularMarketChangePercent": pct, "regularMarketTime": pd.Timestamp(when, tz=tz), **more}


def hours(*days, tz=NY, volume=60e6):
    rows = {pd.Timestamp(f"{d} {h}", tz=tz): p for d, prices in days for h, p in zip(("09:30", "12:30", "15:30"), prices)}
    c = pd.Series(rows, dtype=float)
    return pd.DataFrame({"Open": c, "High": c + 0.5, "Low": c - 0.5, "Close": c, "Volume": volume / 3})


def closes(df):
    return {t.date().isoformat(): round(float(c), 2) for t, c in df["Close"].dropna().items()}


def never():
    raise AssertionError("asked for hourly bars without a gap")


HOURS_22 = lambda: hours((D21, (141, 141, 141.48)), (D22, (134.44, 134.1, 134.91)))


# The bug: the 22nd is gone or blank and the 23rd is running
@pytest.mark.parametrize("blank", [False, True])
def test_missing_yesterday_during_the_session(blank):
    df = daily({**NVDA, **({"2026-12-22": float("nan")} if blank else {}), "2026-12-23": 134.39})
    df, rebuilt, lost = gaps.mend(df, meta(134.39, -0.4, "2026-12-23 09:33"), HOURS_22)
    assert rebuilt == (D22,) and lost == ()
    assert closes(df)["2026-12-22"] == 134.93                     # official, the hourly bars end at 134.91
    row = df.loc[pd.Timestamp(D22, tz=NY)]
    assert (row["Open"], row["High"], row["Low"]) == (134.44, 135.41, 133.6)
    assert row["Volume"] == pytest.approx(100e6)                  # the auctions the hourly bars leave out are added
    assert list(df.index) == sorted(df.index)


def test_missing_yesterday_before_the_opening_bell():
    """The header is still yesterday's, so the whole latest day is missing"""
    df, rebuilt, _ = gaps.mend(daily(NVDA), meta(134.93, -4.603, "2026-12-22 16:00", regularMarketVolume=198e6), HOURS_22)
    assert rebuilt == (D22,) and closes(df)["2026-12-22"] == 134.93 and df["Volume"].iloc[-1] == 198e6
    assert gaps.header(meta(134.93, -4.603, "2026-12-22 16:00")).before == pytest.approx(141.44, abs=0.001)


def test_blank_newest_bar_after_the_close():
    df = daily({**NVDA, "2026-12-22": float("nan")})
    df, rebuilt, _ = gaps.mend(df, meta(134.93, -4.603, "2026-12-22 16:00", regularMarketDayHigh=136.2, regularMarketDayLow=133.9), HOURS_22)
    assert rebuilt == (D22,) and closes(df)["2026-12-22"] == 134.93
    assert (df["High"].iloc[-1], df["Low"].iloc[-1]) == (136.2, 133.9)


def test_only_the_close_is_blank_in_the_evening():
    df = daily({**NVDA, "2026-12-22": 0})
    df[["Close", "Adj Close"]] = df[["Close", "Adj Close"]].where(df["Close"] > 0)
    df.loc[df.index[-1], ["Open", "High", "Low"]] = [134.4, 136, 133]
    out, rebuilt, _ = gaps.mend(df, meta(134.93, -4.603, "2026-12-22 16:00"), never)
    assert rebuilt == () and closes(out)["2026-12-22"] == 134.93 and out["Open"].iloc[-1] == 134.4


def test_missing_yesterday_after_the_close():
    df = daily({**NVDA, "2026-12-23": 135.5})
    df, rebuilt, _ = gaps.mend(df, meta(135.5, 0.422, "2026-12-23 16:00"), HOURS_22)
    assert rebuilt == (D22,) and closes(df)["2026-12-22"] == 134.93 and closes(df)["2026-12-23"] == 135.5


def test_without_hourly_bars_only_the_close_is_filled():
    def down():
        raise ConnectionError
    df, rebuilt, lost = gaps.mend(daily({**NVDA, "2026-12-23": 134.39}), meta(134.39, -0.4, "2026-12-23 09:33"), down)
    row = df.loc[pd.Timestamp(D22, tz=NY)]
    assert rebuilt == (D22,) and lost == () and round(row["Close"], 2) == 134.93
    assert row["Low"] <= row["Close"] <= row["High"] and row["Volume"] == 100e6


def test_an_older_gap_that_cannot_be_filled_is_reported():
    df = daily({"2026-12-16": 130, "2026-12-17": 137.77, "2026-12-21": 141.44, "2026-12-22": 134.93, "2026-12-23": 134.39})
    out, rebuilt, lost = gaps.mend(df, meta(134.39, -0.4, "2026-12-23 09:33"), lambda: pd.DataFrame())
    assert rebuilt == () and lost == (date(2026, 12, 18),) and closes(out) == closes(df)
    bars = market.clean_bars(out)
    bars.attrs["about"] = market.About(lost=lost)
    assert market.gap_note(bars) == "Yahoo has no prices for December 18, so the averages and signals are missing that day."


# Not gaps
def test_weekends_and_holidays_are_not_gaps():
    df = daily({"2026-11-24": 100, "2026-11-25": 101, "2026-11-27": 102, "2026-11-30": 103})      # Thanksgiving and a weekend
    assert gaps.mend(df, meta(103, 0.98, "2026-11-30 11:00"), never)[1:] == ((), ())
    df = daily({"2026-12-23": 100, "2026-12-24": 101, "2026-12-28": 102})
    assert gaps.mend(df, meta(102, 0.99, "2026-12-28 11:00"), never)[1:] == ((), ())
    df = daily({"2021-12-30": 100, "2021-12-31": 101, "2022-01-03": 102})      # New Year on a Saturday: no day off
    assert gaps.mend(df, meta(102, 0.99, "2022-01-03 11:00"), never)[1:] == ((), ())


def test_a_day_the_calendar_does_not_know_was_closed():
    """The market closes for a day of mourning now and then"""
    df = daily({"2025-01-07": 100, "2025-01-08": 101, "2025-01-10": 102})
    for source in (lambda: hours((date(2025, 1, 8), (100, 101, 101))), lambda: pd.DataFrame()):
        assert gaps.mend(df, meta(102, 0.99, "2025-01-10 11:00"), source)[1:] == ((), ())


def test_foreign_listing():
    tokyo = {"2026-12-18": 3314, "2026-12-21": 3440, "2026-12-22": 3573, "2026-12-23": 3595}
    m = meta(3595, 0.616, "2026-12-23 15:30", tz="Asia/Tokyo")
    assert gaps.mend(daily(tokyo, "Asia/Tokyo"), m, never)[1:] == ((), ())
    # New York's calendar says nothing about Tokyo, so the change is what gives a gap away
    del tokyo["2026-12-22"]
    df, rebuilt, _ = gaps.mend(daily(tokyo, "Asia/Tokyo"), m, lambda: hours((D21, (3400, 3420, 3440)), (D22, (3500, 3550, 3570)), tz="Asia/Tokyo"))
    assert rebuilt == (D22,) and closes(df)["2026-12-22"] == pytest.approx(3573, abs=0.05)


def test_crypto_goes_by_its_own_days():
    """Its header is over 24 hours: +1.9% while the day since midnight was -3.5%"""
    btc = daily({"2026-12-21": 44984.32, "2026-12-22": 47983.52, "2026-12-23": 46298.0}, "UTC")
    m = meta(46298.0, 1.892, "2026-12-23 14:34", "CRYPTOCURRENCY", "UTC")
    assert gaps.mend(btc, m, never)[1:] == ((), ()) and gaps.header(m).before is None and not gaps.clash(btc, m)


def test_split_today():
    """Yahoo has already divided the older bars, and its change allows for it too"""
    df = daily({"2026-12-21": 100, "2026-12-22": 101, "2026-12-23": 102})
    df.loc[df.index[-1], "Stock Splits"] = 10
    m = meta(102, 0.99, "2026-12-23 11:00")
    assert gaps.mend(df, m, never)[1:] == ((), ()) and not gaps.clash(df, m)


def test_dividend_today():
    """The adjusted close from before is lower, but the change people see isn't"""
    df = daily({"2026-12-21": 100, "2026-12-22": 100, "2026-12-23": 99}, factor=[0.98, 0.98, 1.0], dividends=[0, 0, 2.0])
    m = meta(99, -1.0, "2026-12-23 11:00")
    assert gaps.mend(df, m, never)[1:] == ((), ())
    bars = market.clean_bars(df)
    bars.attrs["about"] = market.About(before=gaps.header(m).before)
    assert market.day_change(bars)[1] == pytest.approx(-1.0) and bars["Close"].iloc[-1] / bars["Close"].iloc[-2] > 1
    # With the day before it missing, that one gets the dividend taken off as well
    out, rebuilt, _ = gaps.mend(df.drop(df.index[1]).assign(), {**m, "regularMarketChangePercent": -2.0}, lambda: pd.DataFrame())
    row = out.loc[pd.Timestamp(D22, tz=NY)]
    assert rebuilt == (D22,) and row["Adj Close"] == pytest.approx(row["Close"] * 0.98)


def test_a_change_that_does_not_match_the_bars_is_logged_and_yahoo_wins(caplog):
    df = daily({"2026-12-21": 100, "2026-12-22": 100, "2026-12-23": 105})
    assert gaps.clash(df, meta(105, 1.0, "2026-12-23 11:00")) and "Using Yahoo's" in caplog.text
    bars = market.clean_bars(df)
    bars.attrs["about"] = market.About(before=105 / 1.01)
    assert market.day_change(bars)[1] == pytest.approx(1.0)


def test_spark_does_not_trust_its_own_closes():
    m = {"instrumentType": "EQUITY", "exchangeTimezoneName": NY, "regularMarketPrice": 134.46, "regularMarketChangePercent": -0.348,
         "regularMarketTime": 1798036536}
    spark = {"meta": m, "timestamp": [1797863400, 1798036200], "indicators": {"quote": [{"close": [141.44, 134.46]}]}}
    assert market._price_now(spark)["pct_change"] == pytest.approx(-0.348)
    del m["regularMarketChangePercent"]
    assert market._price_now(spark) is None


# The whole way through
@pytest.fixture
def gap(monkeypatch):
    day = fake_yahoo.trading_days(3)[-2].date()
    g = {"symbols": {"AAPL", "KO", "SPY", "XLK", "^GSPC"}, "day": day, "how": "gone"}
    monkeypatch.setitem(fake_yahoo.state, "gap", g)
    return g


@pytest.mark.parametrize("how", ["gone", "null"])
def test_every_page_shows_the_right_change(client, gap, monkeypatch, how):
    gap["how"] = how
    get = lambda: {"quote": client.post("/api/quote", json={"tickers": ["AAPL", "KO"]}).json,
                   "first": client.post("/api/quote/first", json={"tickers": ["AAPL", "KO"]}).json,
                   "heat": {s["symbol"]: s["pct"] for s in client.get("/api/heatmap").json["sectors"]},
                   "index": client.get("/api/market-summary").json["indices"]["^GSPC"]["pct"],
                   "chart": client.get("/api/chart/AAPL?range=3M").json}
    wrong = get()
    bars = market.daily("AAPL")
    assert market.about(bars).rebuilt == (gap["day"],) and gap["day"] in bars.index.date
    market.daily_many(["MSFT"])                                   # yfinance looks up the time zone the first time
    market._cache.clear()
    fake_yahoo.state["requests"].clear()
    market.daily_many(["MSFT"])
    assert len(fake_yahoo.state["requests"]) == 1                 # nothing extra without a gap
    monkeypatch.delitem(fake_yahoo.state, "gap")
    market.reset()
    with client.application.app_context():
        from pgstock.models import QuoteCache, db
        db.session.query(QuoteCache).delete()
        db.session.commit()
    right, full = get(), market.daily("AAPL")
    for s in ("AAPL", "KO"):
        assert wrong["quote"][s]["pct_change"] == pytest.approx(right["quote"][s]["pct_change"], abs=0.0151)
        assert wrong["quote"][s]["rsi"] == pytest.approx(right["quote"][s]["rsi"], abs=0.1)
        assert wrong["quote"][s]["ma20"] == pytest.approx(right["quote"][s]["ma20"], abs=0.01)
    assert wrong["heat"]["XLK"] == pytest.approx(right["heat"]["XLK"], abs=0.0151) and wrong["index"] == pytest.approx(right["index"], abs=0.011)
    assert wrong["chart"]["dates"] == right["chart"]["dates"] and wrong["chart"]["day_pct"] == pytest.approx(right["chart"]["day_pct"], abs=0.0151)
    assert len(bars) == len(full) and wilder_rsi(bars["Close"]).iloc[-1] == pytest.approx(wilder_rsi(full["Close"]).iloc[-1], abs=0.1)
    assert bars["Volume"].iloc[-2] == pytest.approx(full["Volume"].iloc[-2], rel=0.01)


def test_a_rebuilt_day_survives_quick_refreshes(gap):
    market.daily_many(["AAPL"])
    later(400)
    fake_yahoo.state["requests"].clear()
    bars = market.daily_many(["AAPL"])["AAPL"].value
    assert fake_yahoo.state["requests"] == ["/v7/finance/quote"]
    assert market.about(bars).rebuilt == (gap["day"],) and gap["day"] in bars.index.date


# Pre-market prices
def test_the_early_price_stays_when_yahoo_refuses_quotes(client, monkeypatch):
    """It was there at 09:15 and gone 25 seconds later: the last quote had got too old and a new one was refused"""
    now = pd.Timestamp.now(NY)
    monkeypatch.setattr(market.time, "sleep", lambda s: None)
    monkeypatch.setattr(market, "out_of_hours", lambda: True)
    real, real_chart = fake_yahoo._quote_row, fake_yahoo._chart
    monkeypatch.setattr(fake_yahoo, "_quote_row", lambda s: {**real(s), "marketState": "PRE", "preMarketPrice": 191.5})

    def chart(symbol, params):
        out = real_chart(symbol, params)
        m = out["chart"]["result"][0]["meta"]
        m["currentTradingPeriod"] = {"pre": {"start": now.timestamp() - 600, "end": now.timestamp() + 600}, "post": {"start": 0, "end": 1}}
        m["fulldayPrice"] = 191.6
        return out
    ask = lambda: client.post("/api/ticker-details", json={"tickers": ["AAPL"]}).json["AAPL"]
    assert ask()["pre_price"] == 191.5
    monkeypatch.setattr(fake_yahoo, "_spark", lambda p, _s=fake_yahoo._spark: _patched(chart, p))
    monkeypatch.setattr(market, "_quotes", lambda s: (_ for _ in ()).throw(market.Refused("AAPL")))
    later(890)
    first = ask()
    later(25)
    assert first["pre_price"] and ask()["pre_price"] == 191.6 and ask()["pre_pct"] == pytest.approx((191.6 / 190 - 1) * 100, abs=0.01)


def _patched(chart, params):
    rows = []
    for s in params["symbols"].split(","):
        c = chart(s, params)["chart"]["result"][0]
        rows.append({"symbol": s, "response": [{"meta": c["meta"], "timestamp": c["timestamp"], "indicators": {
            "quote": [{"close": c["indicators"]["quote"][0]["close"]}]}}]})
    return {"spark": {"result": rows, "error": None}}


def test_a_blank_row_for_a_day_that_has_not_started_is_not_a_gap():
    """Before the opening bell the header is still from the day before"""
    df = daily({**NVDA, "2026-12-22": 134.93, "2026-12-23": float("nan")})
    out, rebuilt, lost = gaps.mend(df, meta(134.93, -4.6, "2026-12-22 16:00"), never)
    assert rebuilt == () and lost == () and closes(out) == closes(df)
