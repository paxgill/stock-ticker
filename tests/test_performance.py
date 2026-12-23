"""Shortcuts that make the app faster and have to give the same answers as the long way"""
import gzip
import json
import re
from datetime import timedelta

import fake_yahoo
import numpy as np
import pandas as pd
import pytest
from helpers import bars, wavy
from sqlalchemy import event

from pgstock import indicators as ind
from pgstock import market
from pgstock import scoreboard as sb
from pgstock.database import cache_get, cache_set
from pgstock.models import PortfolioPosition, QuoteCache, db, utcnow
from pgstock.presets import DEFAULT_PROFILE, preset_to_profile
from pgstock.signals import analyze_many, analyze_ticker, replay_signals

hits = lambda part="": sum(part in p for p in fake_yahoo.state["requests"])
TICKERS = ["AAPL", "KO", "MSFT", "NVDA", "F"]


def later(seconds):
    """As if everything had been fetched that long ago"""
    for r in market._cache.values():
        r.fetched_at -= timedelta(seconds=seconds)
        if r.full_at:
            r.full_at -= timedelta(seconds=seconds)


# One request for every price
def test_a_refresh_is_one_request():
    first = market.daily_many(TICKERS)
    later(400)
    fake_yahoo.state["requests"].clear()
    second = market.daily_many(TICKERS)
    assert fake_yahoo.state["requests"] == ["/v7/finance/quote"]
    for s in TICKERS:
        pd.testing.assert_frame_equal(first[s].value, second[s].value)
        assert second[s].age < 60 and not second[s].stale and market.about(second[s].value) == market.about(first[s].value)


def quote_for(b, **changes):
    last, day = b.iloc[-1], b.index[-1]
    return {"exchangeTimezoneName": "America/New_York", "regularMarketTime": (day.tz_localize("America/New_York") + pd.Timedelta(hours=12)).timestamp(),
            "regularMarketPrice": last["CloseRaw"] + 1, "regularMarketPreviousClose": b["CloseRaw"].iloc[-2], "regularMarketOpen": 90.0,
            "regularMarketDayHigh": 300.0, "regularMarketDayLow": 80.0, "regularMarketVolume": 5e6, **changes}


def test_a_quote_replaces_the_last_day():
    b = market.daily("AAPL")
    out = market.with_quote(b, quote_for(b))
    assert out.iloc[-1].tolist() == [90, 300, 80, b["CloseRaw"].iloc[-1] + 1, 5e6, b["CloseRaw"].iloc[-1] + 1]
    pd.testing.assert_frame_equal(out.iloc[:-1], b.iloc[:-1])
    assert b["High"].iloc[-1] != 300, "the cached table must not change"


@pytest.mark.parametrize("changes", [
    {"regularMarketTime": 1.0}, {"regularMarketPreviousClose": 47.5}, {"regularMarketPrice": None},
    {"regularMarketPrice": float("nan")}, {"regularMarketOpen": 0}, {"regularMarketVolume": None}, {"exchangeTimezoneName": "Mars/Base"}])
def test_a_quote_that_does_not_fit_is_not_used(changes):
    # Another day, a split since yesterday, or something missing
    b = market.daily("AAPL")
    assert market.with_quote(b, quote_for(b, **changes)) is None


def test_a_split_fetches_the_whole_history_again(monkeypatch):
    market.daily("AAPL")
    later(400)
    real = fake_yahoo._quote_row
    monkeypatch.setattr(fake_yahoo, "_quote_row", lambda s: {**real(s), "regularMarketPreviousClose": 47.5})
    fake_yahoo.state["requests"].clear()
    assert market.daily("AAPL") is not None and hits("chart/AAPL") >= 1


def test_whole_histories_are_renewed_a_few_at_a_time():
    many = [f"T{i}" for i in range(20)]
    market.daily_many(many)
    later(market.FULL_AGAIN + 60)
    fake_yahoo.state["requests"].clear()
    market.daily_many(many)
    market._pool.submit(int).result()
    for f in list(market._running.values()):
        f.result()
    assert len({p for p in fake_yahoo.state["requests"] if "chart/" in p}) == market.FULL_AT_ONCE
    later(market.FULL_LIMIT)
    fake_yahoo.state["requests"].clear()
    market.daily_many(many)
    assert len({p for p in fake_yahoo.state["requests"] if "chart/" in p}) == 20


def test_prices_still_come_when_quotes_are_refused(monkeypatch):
    market.daily_many(TICKERS)
    later(400)

    def refuse(symbols):
        raise market.Refused("quotes")
    monkeypatch.setattr(market, "_quotes", refuse)
    monkeypatch.setattr(market.time, "sleep", lambda s: None)
    got = market.daily_many(TICKERS)
    assert set(got) == set(TICKERS) and all(r.age < 60 and not r.stale for r in got.values())


# Saved prices
def test_first_prices_are_one_request_and_equal_the_full_quote(client):
    names = [*TICKERS, "LATE", "ZZZZ"]
    fake_yahoo.state["requests"].clear()
    first = client.post("/api/quote/first", json={"tickers": names}).json
    assert fake_yahoo.state["requests"] == ["/v7/finance/spark"]
    assert client.get("/api/quote/saved").json == {}           # not saved, they aren't whole quotes
    full = client.post("/api/quote", json={"tickers": names}).json
    assert set(first) == set(TICKERS) | {"LATE"}
    for s, q in first.items():
        assert {k: q[k] for k in ("price", "currency", "last_trade")} == {k: full[s][k] for k in ("price", "currency", "last_trade")}, s
        # Yahoo's own change comes with three decimals of a percent
        assert q["pct_change"] == pytest.approx(full[s]["pct_change"], abs=0.0151)
        assert q["change"] == pytest.approx(full[s]["change"], abs=q["price"] * 2e-5 + 0.011)
        assert "rsi" not in q
    # Now the histories are here, and a normal refresh is as quick
    later(400)
    fake_yahoo.state["requests"].clear()
    assert client.post("/api/quote/first", json={"tickers": TICKERS}).json == {} and fake_yahoo.state["requests"] == []


def test_first_prices_ask_for_twenty_at_a_time():
    got = market.prices_now([f"S{i:02d}" for i in range(41)])
    assert len(got) == 41 and hits("spark") == 3


def test_first_prices_leave_out_what_they_cannot_tell():
    day = 86400
    now = 1_800_000_000 // day * day

    def answer(kind, closes, pct=10.0):
        return {"meta": {"exchangeTimezoneName": "UTC", "regularMarketPrice": 110, "regularMarketTime": now + 3600, "instrumentType": kind,
                         "regularMarketChangePercent": pct},
                "timestamp": [now - day * (len(closes) - 1 - i) for i in range(len(closes))], "indicators": {"quote": [{"close": closes}]}}
    assert market._price_now(answer("EQUITY", [90, 100, None]))["change"] == pytest.approx(10)
    assert market._price_now(answer("EQUITY", [90, None, 110]))["change"] == pytest.approx(10)      # a day is missing
    assert market._price_now(answer("EQUITY", [90, 100, 110], None)) is None
    assert market._price_now(answer("CRYPTOCURRENCY", [90, 100, 110], 3.0))["change"] == 10         # not the 24-hour one
    assert market._price_now(answer("CRYPTOCURRENCY", [90, None, 110])) is None
    assert market._price_now({}) is None


def test_saved_quotes_come_with_their_age_and_without_yahoo(client, app):
    client.post("/api/watchlist", json={"symbol": "AAPL"})
    client.post("/api/quote", json={"tickers": ["AAPL", "MSFT"]})
    with app.app_context():
        QuoteCache.query.update({"fetched_at": utcnow() - timedelta(hours=3)})
        db.session.add(PortfolioPosition(symbol="KO", shares=1, cost_basis=1))
        db.session.commit()
    fake_yahoo.set_mode("down")
    fake_yahoo.state["requests"].clear()
    saved = client.get("/api/quote/saved").json
    assert list(saved) == ["AAPL"] and saved["AAPL"]["price"] == 190 and 10790 < saved["AAPL"]["age_s"] < 10810
    assert hits() == 0
    with app.app_context():
        QuoteCache.query.update({"fetched_at": utcnow() - timedelta(days=9)})
        db.session.commit()
    assert client.get("/api/quote/saved").json["AAPL"]["stale"] is True


# Many at once is the same as one by one
SERIES = {"wavy": bars(wavy()), "short": bars(wavy(45)), "flat": bars(np.full(300, 50.0)), "no volume": bars(wavy(320), volume=0),
          "random": bars(100 * np.exp(np.cumsum(np.random.default_rng(3).normal(0, 0.02, 420))))}


@pytest.mark.parametrize("preset", [None, "mean_reversion_rsi2"])
def test_replay_equals_the_engine_on_each_day(preset):
    profile = preset_to_profile(preset) if preset else DEFAULT_PROFILE
    for name, b in SERIES.items():
        records = {r["bar_index"]: r["analysis"] for r in replay_signals(name, b, profile)}
        assert min(records) == 19
        for i in [*range(19, 45), 199, 200, 251, 252, 253, 299, len(b) - 1]:
            if i < len(b):
                assert records[i] == analyze_ticker(name, b.iloc[:i + 1], profile), (name, i)


def test_many_tickers_at_once():
    items = [*SERIES.items(), ("none", None), ("tiny", bars([1, 2, 3])), ("no high", bars(wavy(60)).drop(columns="High"))]
    together = analyze_many(items, DEFAULT_PROFILE)
    assert together == [analyze_ticker(s, b, DEFAULT_PROFILE) for s, b in items] and together[-3:] == [None] * 3


def test_indicators_on_a_table_match_one_column_at_a_time():
    both = [SERIES["wavy"].tail(300), SERIES["random"].tail(300)]
    table = {c: pd.DataFrame({i: b[c].to_numpy() for i, b in enumerate(both)}) for c in ("High", "Low", "Close")}
    adx, rsi, pct_b = ind.adx(table["High"], table["Low"], table["Close"]), ind.wilder_rsi(table["Close"]), ind.bollinger(table["Close"])["pct_b"]
    for i, b in enumerate(both):
        b = b.reset_index(drop=True)
        assert adx["adx"][i].equals(ind.adx(b["High"], b["Low"], b["Close"])["adx"].rename(i))
        assert rsi[i].equals(ind.wilder_rsi(b["Close"]).rename(i)) and pct_b[i].equals(ind.bollinger(b["Close"])["pct_b"].rename(i))


def test_rank_correlation_matches_pandas():
    rng = np.random.default_rng(5)
    for _ in range(30):
        a, b = rng.integers(0, 6, 25).astype(float), rng.normal(size=25).round(1)
        a[3], b[7] = np.nan, np.nan
        df = pd.DataFrame({"a": a, "b": b}).dropna()
        ic, n = sb._spearman([None if x != x else x for x in a], list(b))
        assert n == len(df) and ic == pytest.approx(df["a"].rank().corr(df["b"].rank()), abs=1e-12)
    assert sb._spearman([1, 1, 1], [1, 2, 3]) == (None, 3)


# Files
def test_page_points_at_files_the_browser_can_keep(client):
    r = client.get("/")
    urls = set(re.findall(r'/[\w./-]+\?v=\w+', r.text))
    assert len(urls) > 40 and r.headers["Cache-Control"] == "no-cache"
    for u in urls:
        f = client.get(u)
        assert f.status_code == 200 and "immutable" in f.headers["Cache-Control"], u
    main = next(u for u in urls if u.startswith("/js/main.js"))
    for u in ("/js/main.js", main[:-2] + "zz"):                    # no version, or one from another release
        assert client.get(u).headers["Cache-Control"] == "no-cache"


def test_changed_file_gets_a_new_address(tmp_path):
    from pgstock.assets import Assets
    (tmp_path / "js").mkdir()
    (tmp_path / "index.html").write_text('<html lang="en"><script src="/js/theme.js"></script><script type="module" src="/js/main.js"></script></html>')
    for name in ("js/theme.js", "js/main.js"):
        (tmp_path / name).write_text("1")
    (tmp_path / "vendor/plotly").mkdir(parents=True)
    (tmp_path / "vendor/plotly/plotly-finance.min.js").write_text("1")
    (tmp_path / "css").mkdir()
    (tmp_path / "css/app.css").write_text("")
    a = Assets(str(tmp_path))
    before = a.index()
    assert a.index() == before
    (tmp_path / "js/main.js").write_text("22")
    assert a.index()[0] != before[0] and a.index()[1] != before[1]


def test_only_files_in_static_are_served(client):
    for path in ("/../app.py", "/%2e%2e/app.py", "/js/../../app.py", "/js", "/js/nope.js", "//etc/passwd", "/a%00b"):
        assert client.get(path).status_code in (404, 308), path


def test_compression_is_only_used_when_asked_for(client):
    client.post("/api/watchlist", json={"symbol": "AAPL"})
    for path in ("/", "/js/main.js", "/css/app.css", "/api/suggestions"):
        plain, small = client.get(path), client.get(path, headers={"Accept-Encoding": "gzip"})
        assert "Content-Encoding" not in plain.headers and small.headers["Content-Encoding"] == "gzip"
        assert gzip.decompress(small.data) == plain.data and "Accept-Encoding" in small.headers["Vary"]
    tag = client.get("/js/main.js").headers["ETag"]
    assert client.get("/js/main.js", headers={"If-None-Match": tag}).status_code == 304
    assert "Content-Encoding" not in client.get("/js/main.js", headers={"Accept-Encoding": "gzip;q=0"}).headers


def test_locked_page_does_not_ask_for_data(make_app):
    c = make_app(APP_PASSWORD="only-for-tests").test_client()
    assert "data-locked" in c.get("/").text and c.get("/api/quote/saved").status_code == 401
    c.post("/api/login", json={"password": "only-for-tests"})
    assert "data-locked" not in c.get("/").text


def test_options_scan_asks_once_per_list_and_chain(client):
    for s in TICKERS:
        client.post("/api/watchlist", json={"symbol": s})
    fake_yahoo.state["requests"].clear()
    rows = client.get("/api/options/signals/recommend/iron_condor").json
    assert len(rows) == 5 and all(leg["quoted"] for r in rows for leg in r["suggested_trade"]["legs"])
    # The list of dates, then the chain for implied volatility and the one with the trade in it
    assert hits("/options/") <= 5 * 3
    fake_yahoo.state["requests"].clear()
    assert client.get("/api/options/chain/AAPL/" + fake_yahoo.expirations()[0].isoformat()).status_code == 200
    assert hits() == 0                                     # it came with the list


# Database
def test_opening_the_scoreboard_does_not_ask_more_for_more_horizons(client, app):
    for s in TICKERS:
        client.post("/api/watchlist", json={"symbol": s})
    client.post("/api/scoreboard/backfill", json={"lookback_days": 40})
    client.get("/api/scoreboard")
    seen = []
    with app.app_context():
        event.listen(db.engine, "before_cursor_execute", lambda *a: seen.append(a[2]))
    assert len(client.get("/api/scoreboard").json["per_ticker"]) == 5
    assert len(seen) <= 5 * 5 + 8


def test_upsert_updates_and_adds(ctx):
    cache_set("A", "x", {"n": 1})
    cache_set("A", "x", {"n": 2})
    cache_set("B", "x", json.loads("[1]"))
    assert cache_get("A", "x") == {"n": 2} and cache_get("B", "x") == [1]
