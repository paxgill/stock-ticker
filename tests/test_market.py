"""The Yahoo layer, quotes and everything built from them"""
import json
import threading
import time
from datetime import date, timedelta

import fake_yahoo
import numpy as np
import pandas as pd
import pytest
import yfinance as yf
from helpers import bars

from pgstock import charts, market, quotes
from pgstock.database import cache_get
from pgstock.models import QuoteCache, db, utcnow

hits = lambda part="": sum(part in p for p in fake_yahoo.state["requests"])


# Shapes yfinance really returns
def test_one_ticker_quote(client):
    # yf.download gives two-level columns even for one ticker, which used to break this
    q = client.post("/api/quote", json={"tickers": ["AAPL"]}).json["AAPL"]
    assert q["price"] == 190 and q["rsi"] is not None and q["ma50"] and not q.get("stale")


@pytest.mark.parametrize("group_by", ["ticker", "column"])
def test_download_shapes_are_understood(group_by):
    df = yf.download(["AAPL"], period="3mo", group_by=group_by, auto_adjust=False, progress=False)
    assert isinstance(df.columns, pd.MultiIndex)
    assert market.clean_bars(df, "AAPL")["Close"].notna().all()


def test_todays_close_comes_from_the_header_when_the_bar_is_blank(client):
    # Seen live an hour after the close: yesterday's price and change were shown as today's
    raw = fake_yahoo.prices("LATE")
    assert np.isnan(raw["close"].iloc[-1])
    today, before = fake_yahoo._late_close[("LATE", fake_yahoo.market_date())], raw["close"].iloc[-2]
    q = client.post("/api/quote", json={"tickers": ["LATE"]}).json["LATE"]
    assert q["price"] == pytest.approx(today, abs=0.01)
    assert q["pct_change"] == pytest.approx((today / before - 1) * 100, abs=0.01)
    assert q["last_trade"] == raw.index[-1].date().isoformat()


@pytest.mark.parametrize("meta", [
    None, {}, {"regularMarketPrice": 9.0}, {"regularMarketPrice": float("nan"), "regularMarketTime": 1797973201},
    {"regularMarketPrice": 9.0, "regularMarketTime": 1797886801}])      # that last one is the day before
def test_a_header_that_does_not_match_is_not_used(meta):
    days = pd.DatetimeIndex(["2026-12-21", "2026-12-22"], tz="America/New_York")
    df = pd.DataFrame({"Close": [10.0, np.nan], "Adj Close": [10.0, np.nan]}, index=days)
    assert market.fill_last_close(df, meta)["Close"].isna().iloc[-1]
    good = market.fill_last_close(df, {"regularMarketPrice": 9.0, "regularMarketTime": 1797973201})
    assert good["Close"].iloc[-1] == 9.0


def test_gaps_are_cleaned():
    b = market.daily("NANN", "1y")
    assert b.notna().all().all() and (b["Close"] > 0).all()
    assert b.index.is_monotonic_increasing and b.index.tz is None
    assert b.index[-1].date() < fake_yahoo.market_date()          # today's half-filled bar is gone


def test_dividend_adjustment():
    b = market.daily("AAPL", "2y")
    assert b["Close"].iloc[0] < b["CloseRaw"].iloc[0] and b["Close"].iloc[-1] == b["CloseRaw"].iloc[-1]


def test_a_year_of_signals_has_momentum(client):
    # period="1y" gave 251 bars and 12-1 momentum needs 253, so it never ran
    client.post("/api/watchlist", json={"symbol": "AAPL"})
    assert "12-1 Momentum" in [s["name"] for s in client.get("/api/suggestions").json[0]["signals"]]


# Cache
def test_requests_are_shared_and_cached():
    threads = [threading.Thread(target=market.daily_many, args=(["AAPL", "KO"],)) for _ in range(6)]
    [t.start() for t in threads], [t.join() for t in threads]
    n = hits("chart/AAPL")
    market.daily("AAPL")
    assert market.daily("AAPL", "6mo") is not None
    assert hits("chart/AAPL") - n <= 1 and n <= 2                 # one for prices, one for the timezone


def test_longer_history_is_reused():
    market.daily("AAPL", "5y")
    n = hits()
    b = market.daily("AAPL", "2y")
    assert hits() == n and 480 < len(b) < 520


def test_unknown_ticker_is_remembered():
    assert market.daily("ZZZ") is None
    n = hits()
    assert market.daily("ZZZ") is None and hits() == n
    assert market.provider.status == "ok"


# Yahoo having trouble
@pytest.mark.parametrize("mode,status", [("down", "down"), ("rate_limited", "rate_limited")])
def test_stops_asking_when_yahoo_fails(client, mode, status):
    fake_yahoo.set_mode(mode)
    client.post("/api/quote", json={"tickers": ["AAPL", "MSFT", "KO", "F", "AMD", "TSLA"]})
    n = hits()
    assert n <= 8
    q = client.post("/api/quote", json={"tickers": ["NVDA"]}).json["NVDA"]
    assert hits() == n and q["code"] in ("rate_limited", "provider_down") and "Yahoo" in q["error"]
    s = client.get("/api/data-status").json
    assert s["provider"] == status and s["message"]
    assert client.get("/api/validate/AAPL").json["valid"] is False


def test_recovers(client):
    fake_yahoo.set_mode("down")
    assert market.daily("AAPL") is None
    fake_yahoo.set_mode("ok")
    market.provider.blocked_until = 0
    assert market.daily("AAPL") is not None
    s = client.get("/api/data-status").json
    assert s["provider"] == "ok" and s["last_success"]


def test_old_quotes_come_back_with_their_age(client, app):
    client.post("/api/quote", json={"tickers": ["AAPL"]})
    with app.app_context():
        QuoteCache.query.update({"fetched_at": utcnow() - timedelta(hours=5)})
        db.session.commit()
    market.reset()
    fake_yahoo.set_mode("rate_limited")
    q = client.post("/api/quote", json={"tickers": ["AAPL"]}).json["AAPL"]
    assert q["stale"] is True and q["price"] == 190 and 17900 < q["age_s"] < 18100


def test_backoff_grows():
    p = market.Provider()
    waits = []
    for _ in range(4):
        p.failed("rate_limited")
        waits.append(p.blocked_until - time.monotonic())
        p.blocked_until = 0
    assert [round(w) for w in waits] == [60, 120, 240, 480]


# Two workers writing the same thing
def test_losing_a_race_to_save_a_quote_is_fine(ctx, monkeypatch):
    real = market.daily_many

    def slow(*a, **k):
        out = real(*a, **k)
        quotes.save_quotes({"AAPL": {"symbol": "AAPL", "price": 1.0}})      # another worker got there first
        return out
    monkeypatch.setattr(market, "daily_many", slow)
    assert quotes.get_quotes(["AAPL"])["AAPL"]["price"] == 190
    assert QuoteCache.query.count() == 1


# Ticker details
def test_details(client):
    d = client.post("/api/ticker-details", json={"tickers": ["AAPL", "SPY", "ZZZZ"]}).json
    a = d["AAPL"]
    # calendar holds plain dates, which the old code threw away
    assert date.fromisoformat(a["earn_date"]) > date.today() - timedelta(days=1) and a["days_to_earn"] >= 0
    assert a["low_52w"] < 190 < a["high_52w"]
    assert a["post_price"] == pytest.approx(190.76) and a["post_pct"] == pytest.approx(0.4)
    assert a["pre_price"] is None                                  # it's after hours in the fake data
    assert a["short_interest"] == 0.031
    assert d["SPY"]["earn_date"] is None and d["ZZZZ"] == {}


def test_failed_earnings_lookup_is_not_remembered(client):
    fake_yahoo.set_mode("down")
    assert client.post("/api/ticker-details", json={"tickers": ["AAPL"]}).json["AAPL"] == {}
    fake_yahoo.set_mode("ok")
    market.provider.blocked_until = 0
    assert client.post("/api/ticker-details", json={"tickers": ["AAPL"]}).json["AAPL"]["earn_date"]


def test_next_earnings():
    today = market.today_et()
    past, soon, later = (today + timedelta(days=d) for d in (-5, 3, 90))
    assert market.next_earnings({"Earnings Date": [later, soon, past]}) == soon.isoformat()
    assert market.next_earnings({"Earnings Date": [past]}) is None
    assert market.next_earnings({"Earnings Date": []}) is None
    assert market.next_earnings({}) is None and market.next_earnings(None) is None


# Correlation
def test_correlation_uses_returns(client, monkeypatch):
    # Two unrelated stocks that both go up: prices correlate, returns don't
    rng = np.random.default_rng(4)
    fake = {s: market.Result(bars(100 * np.exp(np.cumsum(rng.normal(0.01, 0.01, 60)))), utc()) for s in ("A", "B")}
    monkeypatch.setattr(market, "daily_many", lambda *a, **k: fake)
    r = client.post("/api/correlation", json={"tickers": ["A", "B"]}).json
    prices = np.corrcoef(fake["A"].value["Close"], fake["B"].value["Close"])[0, 1]
    assert prices > 0.9 and abs(r["matrix"][0][1]) < 0.4
    assert r["basis"] == "daily returns" and r["observations"] == 59 and r["matrix"][0][0] == 1


def utc():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc)


def test_compare_one_ticker(client):
    r = client.post("/api/compare", json={"tickers": ["AAPL"], "range": "1M"}).json
    assert r["series"]["AAPL"][0] == 0 and len(r["dates"]) == len(r["series"]["AAPL"])


# Charts
@pytest.mark.parametrize("rng", charts.RANGES)
def test_chart_ranges(client, rng):
    c = client.get(f"/api/chart/AAPL?range={rng}").json
    n = len(c["dates"])
    assert n > 4 and all(len(c[k]) == n for k in ("open", "high", "low", "close", "volume", "ma20", "ma50", "ma200"))
    assert c["ma200"][0] is not None, "there is enough history before the first candle"
    assert len(set(c["dates"])) == n


def test_weekly_chart_shows_daily_averages(client):
    c = client.get("/api/chart/AAPL?range=3Y").json
    closes = market.daily("AAPL", "5y")["Close"]
    assert c["interval"] == "week" and 150 < len(c["dates"]) < 162
    assert c["ma20"][-1] == pytest.approx(closes.tail(20).mean(), abs=1e-3)
    assert c["close"][-1] == pytest.approx(closes.iloc[-1], abs=1e-3)


def test_chart_with_gaps_is_valid_json(client):
    r = client.get("/api/chart/NANN")
    assert r.status_code == 200
    json.loads(r.text, parse_constant=lambda x: pytest.fail(x))


def averages(closes):
    s = pd.Series(closes, index=pd.bdate_range("2024-01-01", periods=len(closes)), dtype=float)
    return s, {n: s.rolling(n).mean() for n in (20, 50, 200)}


def test_strong_buy_needs_an_average_about_to_cross_up():
    good = {"revenue_growth": 0.1, "earnings_growth": 0.1, "data_source": "yfinance"}
    falling = averages(np.r_[np.linspace(50, 100, 260), np.linspace(99, 80, 38)])
    rising = averages(np.r_[np.linspace(100, 50, 260), np.linspace(51, 75, 45)])
    down, up = charts.convergence(*falling), charts.convergence(*rising)
    assert [c["direction"] for c in down if c["type"] == "ma50_ma200"] == ["bearish"]
    assert not charts.is_strong_buy(good, down)
    assert any(c["direction"] == "bullish" for c in up) and charts.is_strong_buy(good, up)
    assert not charts.is_strong_buy({**good, "earnings_growth": -0.1}, up)


def test_crosses():
    s, avg = averages(np.r_[np.linspace(100, 50, 260), np.linspace(51, 120, 140)])
    c = charts.crosses(s, avg, s.index)
    assert [x["type"] for x in c] == ["golden_cross"]
    when = pd.Timestamp(c[0]["date"])
    assert avg[50][when] >= avg[200][when]


# The rest
def test_heatmap_summary_and_movers(client):
    h = client.get("/api/heatmap").json
    assert len(h["sectors"]) == 11 and h["n_up"] + h["n_dn"] <= 11
    assert len(client.get("/api/market-summary").json["indices"]) == 3
    r = client.get("/api/surge-crash/AAPL?type=crash&n=3").json["results"]
    assert len(r) == 3 and r[0]["change"] <= r[1]["change"] < 0
    assert client.get("/api/surge-crash/AAPL?type=x").status_code == 400


def test_nothing_failed_gets_cached_as_real(ctx):
    fake_yahoo.set_mode("down")
    from pgstock.fundamentals import fundamentals
    assert fundamentals("AAPL")["source"] is None and "Yahoo" in fundamentals("AAPL")["reason"]
    assert cache_get("AAPL", "fundamentals") is None


# Yahoo refusing our session. All of this was seen on the real Yahoo.
class Unauthorized(Exception):
    response = type("R", (), {"status_code": 401})


@pytest.fixture
def no_sleep(monkeypatch):
    monkeypatch.setattr(market.time, "sleep", lambda s: None)


def test_a_refused_session_is_retried(monkeypatch, no_sleep):
    tries = []

    def flaky(symbol):
        tries.append(symbol)
        if len(tries) == 1:
            raise Unauthorized
        return {"a": 1, "b": 2, "c": 3}
    monkeypatch.setattr(market, "_info", flaky)
    assert market.info("AAPL")["a"] == 1


def test_a_refused_session_does_not_stop_prices(client, monkeypatch, no_sleep):
    def refuse(symbol):
        raise Unauthorized
    monkeypatch.setattr(market, "_info", refuse)
    assert market.info("KO") == {} and market.provider.status == "ok"
    assert market.daily("KO") is not None
    n = hits()
    r = client.get("/api/options/summary/AAPL")                    # waits instead of asking again
    assert hits() == n and r.status_code == 503 and r.json["code"] == "rate_limited"
    s = client.get("/api/data-status").json
    assert s["provider"] == "ok" and "Prices still work" in s["message"]


def test_refused_options_are_not_reported_as_no_options(client, monkeypatch, no_sleep):
    """yfinance turns a 401 into an empty list of expirations"""
    real = fake_yahoo._answer

    class Denied(fake_yahoo.Response):
        status_code = 401
    monkeypatch.setattr(yf.data.YfData, "get", lambda self, url, params=None, timeout=30: Denied(
        {"finance": {"error": {"code": "Unauthorized"}}}) if "/options/" in url else fake_yahoo.Response(real(url, params)))
    for path in ("summary/AAPL", "expirations/AAPL", f"chain/AAPL/{fake_yahoo.expirations()[3]}"):
        market.provider.reset()
        assert client.get(f"/api/options/{path}").status_code == 503, path


def test_error_text_kept_as_a_token_is_dropped():
    data = yf.data.YfData()
    for bad in ("Too Many Requests\r\n", "<html>", '{"finance":1}', ""):
        data._crumb = bad
        market._fix_session()
        assert data._crumb is None
    data._crumb = "3xMuttYsYbY"
    market._fix_session()
    assert data._crumb == "3xMuttYsYbY"
    data._crumb = None


def test_prices_that_are_refused_are_not_reported_as_unknown_tickers(client, monkeypatch, no_sleep):
    """A 403 for the price history was treated like one for company info: "Prices still work", next to no prices"""
    def refuse(*a):
        raise Unauthorized
    monkeypatch.setattr(market, "_daily_bars", refuse)
    q = client.post("/api/quote", json={"tickers": ["KO"]}).json["KO"]
    assert q["code"] == "provider_down"
    assert client.get("/api/data-status").json["provider"] == "down"
