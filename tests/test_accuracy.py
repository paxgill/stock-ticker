"""Mistakes found by comparing the app with real data. See each test for what used to be wrong."""
import math
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from pgstock import evidence, history, market, quotes, risk, snapshots
from pgstock import fundamentals as fund
from pgstock import indicators as ind
from pgstock import options as opt
from pgstock.signals import detect_surge_crash


def table(closes, start="2026-01-05", freq="B", **columns):
    c = pd.Series(np.asarray(closes, float), pd.date_range(start, periods=len(closes), freq=freq))
    df = pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Volume": 1000.0, "CloseRaw": c})
    return df.assign(**columns)


def session(bars, opens, closes, **kw):
    bars.attrs["about"] = market.About(day=opens.date(), opens=opens.timestamp(), closes=closes.timestamp(), **kw)
    return bars


# Prices
def test_a_day_yahoo_leaves_out_for_crypto_is_filled():
    # Bitcoin showed +3.9% on a day it was down 2.6%, because yesterday was missing
    df = pd.DataFrame({"Open": [90.0, 100, 110], "High": [101.0, 106, 111], "Low": [89.0, 99, 100], "Close": [100.0, 105, 107],
                       "Adj Close": [100.0, 105, 107], "Volume": [5.0, 6, 7]},
                      index=pd.DatetimeIndex(["2026-12-20", "2026-12-21", "2026-12-23"], tz="UTC"))
    out = market.fill_missing_days(df)
    day = out.loc["2026-12-22"]
    assert len(out) == 4 and (day["Open"], day["Close"], day["High"], day["Low"]) == (105, 110, 110, 105)
    assert market.fill_missing_days(out).equals(out)


def test_hourly_bars_keep_the_exchanges_own_dates():
    # Tokyo's Tuesday morning was labelled Monday evening, New York time
    df = pd.DataFrame({"Close": [1.0, 2]}, index=pd.DatetimeIndex(["2026-12-22 09:00", "2026-12-22 10:00"], tz="Asia/Tokyo"))
    assert [str(t) for t in market.clean_bars(df, intraday=True).index] == ["2026-12-22 09:00:00", "2026-12-22 10:00:00"]


def test_52_week_range_is_a_calendar_year_of_real_prices():
    # Crypto trades 365 days a year, so 252 bars were only 8 months. Dividends also lowered the old prices.
    closes = [500.0] * 5 + [300.0] + [100.0] * 359
    q = quotes.quote_from_bars("X", table(closes, "2025-12-24", "D"))
    assert q["high_52w"] == 500
    paid = table([100.0] * 100)
    paid[["Open", "High", "Low", "Close"]] *= 0.9
    q = quotes.quote_from_bars("X", paid)
    assert (q["low_52w"], q["high_52w"]) == (100, 100)
    assert quotes.year_range(paid) == pytest.approx((100, 100))        # the card uses this when Yahoo gives no company info


def test_price_before_a_split_is_the_one_people_paid():
    # Netflix "traded at" $110 in November 2025. It was $1,100, and split 10 for 1 later that month.
    rec = {"price_close_adj": 110.0, "price_close_raw": 110.0, "snapshot_date": "2025-11-03"}
    out = snapshots._price_disclosure(rec, ((date(2025, 11, 17), 10.0), (date(2024, 1, 2), 3.0)))
    assert out["as_traded"] == 1100 and out["corporate_action"]


def test_biggest_moves_are_percent_from_close_to_close():
    # The page shows a % sign, but these were dollars, and left out what happened overnight
    dates, changes = detect_surge_crash(table([200, 220, 209]), "surge", 5)
    assert (dates, changes) == (["2026-01-06"], [10.0])
    assert detect_surge_crash(table([200, 220, 209]), "crash", 5)[1] == [-5.0]


# Time of day
def test_a_bar_is_final_when_its_own_market_has_closed(monkeypatch):
    ny = lambda *a: datetime(*a, tzinfo=market.NY)
    half_day = session(table([1, 2], "2026-12-23"), ny(2026, 12, 24, 9, 30), ny(2026, 12, 24, 13))
    utc = lambda *a: datetime(*a, tzinfo=timezone.utc)
    coin = session(table([1, 2], "2026-12-21", "D"), utc(2026, 12, 22), utc(2026, 12, 22, 23, 59), kind="CRYPTOCURRENCY")
    for bars, now, n in ((half_day, ny(2026, 12, 24, 12, 59), 1), (half_day, ny(2026, 12, 24, 13, 10), 2),
                         (coin, ny(2026, 12, 22, 16, 30), 1), (coin, ny(2026, 12, 22, 19, 10), 2)):
        monkeypatch.setattr(market, "now_et", lambda now=now: now)
        assert len(history.finished(bars)) == n


def test_volume_during_the_day_is_scaled_to_a_full_day():
    # Every stock looked "quiet" until the afternoon, which also pulled scores toward 50
    ny = lambda *a: datetime(*a, tzinfo=market.NY)
    bars = session(table([10.0] * 30, "2026-11-11", Volume=[1000.0] * 29 + [500.0]), ny(2026, 12, 22, 9, 30), ny(2026, 12, 22, 16))
    assert bars.index[-1].date() == date(2026, 12, 22)
    at = ny(2026, 12, 22, 12, 30)
    q = quotes.quote_from_bars("X", bars, at)
    assert q["rvol"] == pytest.approx(0.98, abs=0.02) and q["volume_raw"] == 500
    assert quotes.quote_from_bars("X", bars, ny(2026, 12, 22, 16, 1))["rvol"] == pytest.approx(0.51, abs=0.01)
    assert market.full_day(bars, ny(2026, 12, 22, 9, 31))["Volume"].iloc[-1] == 1000      # too early to tell
    assert bars["Volume"].iloc[-1] == 500
    bars.attrs["about"] = market.About(day=date(2026, 12, 22), opens=1, closes=ny(2030, 1, 1).timestamp(), kind="CRYPTOCURRENCY")
    assert market.full_day(bars, at) is bars          # Yahoo's crypto volume is always the last 24 hours


# Indicators
def test_wilder_smoothing_is_exact_from_the_start():
    # RSI was up to 14 points off in a stock's first weeks
    s = pd.Series(np.random.default_rng(1).normal(0, 1, 60)).cumsum() + 50
    s.iloc[0] = np.nan
    pd.testing.assert_series_equal(ind.wilder_ema(s, 14), ind.wilder_ema_seeded(s, 14))


# Fundamentals
def fact(start, end, val, form="10-Q", filed="2026-02-01"):
    return {"start": start, "end": end, "val": val, "form": form, "filed": filed}


def gaap(**tags):
    return {tag: {"units": {"USD": rows}} for tag, rows in tags.items()}


Q = [("2025-01-01", "2025-03-31"), ("2025-04-01", "2025-06-30"), ("2025-07-01", "2025-09-30")]


def test_revenue_is_the_total_and_not_only_sales_to_customers():
    # Berkshire's insurance was missing, a third of its revenue, and 96% of Circle's
    q = fund.sec_quarters(gaap(RevenueFromContractWithCustomerExcludingAssessedTax=[fact(*Q[0], 64), fact(*Q[1], 70)], Revenues=[fact(*Q[0], 95)]))
    assert q["revenue"] == {"2025-03-31": 95, "2025-06-30": 70}
    bank = fund.sec_quarters(gaap(Revenues=[fact(*Q[0], 80)], RevenuesNetOfInterestExpense=[fact(*Q[0], 46)]))
    assert bank["revenue"] == {"2025-03-31": 46}


def test_profit_ignores_proxy_statements_and_does_not_mix_definitions():
    # Proxy statements repeat the year's profit in thousands or by another definition, and are filed later
    year = ("2025-01-01", "2025-12-31")
    rows = [*(fact(*k, 10) for k in Q), fact(*year, 45, "10-K"), fact(*year, 0.045, "DEF 14A", "2026-04-01")]
    assert fund.sec_quarters(gaap(NetIncomeLoss=rows))["net"]["2025-12-31"] == 15
    mixed = gaap(NetIncomeLoss=[fact(*k, 10) for k in Q], ProfitLoss=[*(fact(*k, 12) for k in Q), fact(*year, 50, "10-K")])
    assert fund.sec_quarters(mixed)["net"] == {"2025-03-31": 10, "2025-06-30": 10, "2025-09-30": 10, "2025-12-31": 14}


def test_statements_say_their_currency_and_drop_impossible_sales():
    out = fund._package("yfinance", {"2025-03-31": 5.0, "2025-06-30": -6.0}, {}, {}, {}, {}, "TWD")
    assert out["currency"] == "TWD" and [r["value"] for r in out["revenue"]] == [5.0]


# Options
def chain(calls, puts):
    side = lambda rows: pd.DataFrame(rows, columns=["strike", "bid", "ask"]).assign(impliedVolatility=0.3)
    return SimpleNamespace(calls=side(calls), puts=side(puts))


def real_chain(spot, years, r, q, vol, strikes, width=0.05):
    price = lambda k, kind: opt.bs_greeks(spot, k, years, r, vol, kind, q)["price"]
    return chain(*([(k, price(k, kind) - width, price(k, kind) + width) for k in strikes] for kind in ("CALL", "PUT")))


def test_greeks_with_dividends():
    c, p = (opt.bs_greeks(100, 95, 0.5, 0.04, 0.3, k, 0.03) for k in ("call", "put"))
    assert c["price"] - p["price"] == pytest.approx(100 * math.exp(-0.015) - 95 * math.exp(-0.02), abs=2e-4)
    assert c["delta"] - p["delta"] == pytest.approx(math.exp(-0.015), abs=2e-4)
    later = opt.bs_greeks(100, 95, 0.5 - 1 / 365, 0.04, 0.3, "call", 0.03)["price"]
    assert c["theta"] == pytest.approx(later - c["price"], abs=1e-3)


def test_volatility_and_dividends_come_back_out_of_the_quotes():
    c = real_chain(100, 0.25, 0.045, 0.06, 0.32, [90, 95, 100, 105, 110])
    assert opt.carry(c, 100, 0.25, 0.045) == pytest.approx(0.06, abs=0.002)
    assert opt.atm_iv(c, 100, 0.25, 0.045) == pytest.approx(0.32, abs=0.002)
    assert opt.atm_iv(chain([(100, 0, 0)], [(100, 0, 0)]), 100, 0.25) == pytest.approx(0.3)      # no quotes, so Yahoo's


def condor(chains, spot=100.0):
    e = (market.today_et() + pd.Timedelta(days=45)).isoformat()
    return opt.build_trade({**opt.STRATEGY_CONFIGS["iron_condor"], "id": "iron_condor"}, spot, 0.3, [e], chains={e: chains}, r=0.045)


def test_suggested_trades_use_strikes_and_prices_that_exist():
    # Half of the suggested strikes weren't listed, and the prices were 34% off on average
    t = condor(real_chain(100, 45 / 365, 0.045, 0, 0.3, [80, 88, 94, 100, 107, 112, 120]))
    assert [(leg["action"], leg["type"], leg["strike"]) for leg in t["legs"]] == [
        ("SELL", "CALL", 107), ("BUY", "CALL", 112), ("SELL", "PUT", 94), ("BUY", "PUT", 88)]
    assert t["quoted"] and all(leg["bid"] < leg["price"] < leg["ask"] for leg in t["legs"])
    assert "halfway" in t["pricing_note"]


def test_quotes_that_promise_free_money_are_not_used():
    c = real_chain(100, 45 / 365, 0.045, 0, 0.3, [90, 95, 100, 105, 110])
    c.calls.loc[c.calls["strike"] == 105, ["bid", "ask"]] = [30.0, 31.0]
    t = condor(c)
    assert not t["quoted"] and t["max_loss"] > 0 and "model" in t["pricing_note"]


# Other countries
def test_correlation_allows_for_markets_that_close_at_other_times():
    # Toyota looked unrelated to the S&P 500, and its beta was negative
    rng = np.random.default_rng(4)
    us = rng.normal(0, 0.01, 1500)
    tokyo = 0.8 * np.r_[0, us[:-1]] + rng.normal(0, 0.006, 1500)        # hears the news a day later
    r = pd.DataFrame({"SPY": us, "T": tokyo})
    plain, shifted = risk.correlations(r)
    assert abs(plain.loc["SPY", "T"]) < 0.1 and not shifted
    fixed, shifted = risk.correlations(r, {"SPY": 21, "T": 6.5})
    assert fixed.loc["SPY", "T"] == pytest.approx(0.8, abs=0.06) and shifted
    assert not risk.correlations(r, {"SPY": 21, "T": 20})[1]


def test_portfolio_total_is_in_dollars(client):
    # 100 Toyota shares at 3,500 yen counted as $350,000
    client.post("/api/portfolio", json={"symbol": "7203.T", "shares": 100, "cost_basis": 3000})
    client.post("/api/portfolio", json={"symbol": "AAPL", "shares": 1, "cost_basis": 100})
    send = lambda **q: client.post("/api/portfolio/summary", json={"quotes": {
        "7203.T": {"price": 3500, "change": 10, "currency": "JPY", **q}, "AAPL": {"price": 200, "change": 1, "currency": "USD"}}}).json
    s = send(usd_rate=0.01)
    assert (s["total_value"], s["total_invested"], s["day_gain"]) == (3700, 3100, 11) and s["converted"] == ["7203.T"]
    assert send()["unconverted"] == ["7203.T"]


# What the signals are worth
def test_evidence_is_shown_and_says_there_is_no_edge(client):
    e = client.get("/api/evidence").json
    assert "No measurable edge" in e["summary"] and e["settings_tried"] == 22
    assert sum(b["n"] for b in e["scores"]) == e["stock_days"]
    assert evidence.after(85) is None and evidence.after(72)["from"] == 70
    client.post("/api/watchlist", json={"symbol": "AAPL"})
    a = client.get("/api/suggestions").json[0]
    assert a["past"] == evidence.after(a["confidence"])
    client.post("/api/profiles", json={"name": "Mine", "risk_tolerance": "Aggressive", "is_active": True})
    assert client.get("/api/suggestions").json[0]["past"] is None        # the test was on other settings


def test_saved_foreign_quotes_keep_their_exchange_rate(client, monkeypatch):
    """The page opens with saved prices, and without a rate it added up yen as if they were dollars"""
    real = market.about
    monkeypatch.setattr(market, "about", lambda b: replace(real(b), currency="JPY"))
    monkeypatch.setattr(market, "usd_rates", lambda currencies, max_age=3600: {"JPY": pd.Series([0.0064])})
    client.post("/api/portfolio", json={"symbol": "7203.T", "shares": 100, "cost_basis": 2000})
    rate = client.post("/api/quote", json={"tickers": ["7203.T"]}).json["7203.T"]["usd_rate"]
    saved = client.get("/api/quote/saved").json
    assert saved["7203.T"]["usd_rate"] == rate
    assert client.post("/api/portfolio/summary", json={"quotes": saved}).json["unconverted"] == []
    monkeypatch.setattr(market, "usd_rates", lambda currencies, max_age=3600: {})        # only the rate can't be had
    assert get_quotes_again(client)["usd_rate"] == rate


def get_quotes_again(client):
    from pgstock.models import QuoteCache, db, utcnow
    with client.application.app_context():
        QuoteCache.query.update({"fetched_at": utcnow() - timedelta(hours=1)})
        db.session.commit()
    return client.post("/api/quote", json={"tickers": ["7203.T"]}).json["7203.T"]
