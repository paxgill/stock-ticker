"""Bugs found in review, one test each"""
import json
from datetime import date, datetime, timedelta, timezone

import fake_yahoo
import numpy as np
import pandas as pd
import pytest
from helpers import bars

from pgstock import alerts, history, market, validate, web
from pgstock import options as engine
from pgstock.basket import run_basket
from pgstock.charts import _list
from pgstock.indicators import round_price
from pgstock.models import AlertEvent, WatchlistItem, db
from pgstock.narratives import generate_options_plan
from pgstock.presets import DEFAULT_PROFILE
from pgstock.quotes import fresh_prices, get_quotes, quote_from_bars
from pgstock.risk import portfolio_risk
from pgstock.signals import analyze_ticker


# Input that used to be a 500
def post(client, path, body, method="POST"):
    return client.open(path, method=method, data=json.dumps(body), content_type="application/json")


HUGE = int("9" * 400)


@pytest.mark.parametrize("path,body", [
    ("/api/portfolio", {"symbol": "KO", "shares": HUGE, "cost_basis": 1}),
    ("/api/trades", {"symbol": "KO", "shares": 1, "price": HUGE}),
    ("/api/position-size", {"entry": 10, "stop": 9, "equity": 1e308}),
    ("/api/backtest", {"symbol": "AAPL", "profile_id": 10 ** 19}),
    ("/api/backtest", {"symbol": "AAPL", "end": "0001-01-01"}),
    ("/api/portfolio/fifo-preview", {"symbol": "\ud800" * 50, "shares": HUGE}),
])
def test_absurd_values_are_bad_input(client, path, body):
    r = post(client, path, body)
    assert r.status_code == 400 and r.json["code"] == "bad_input"


def test_odd_text_can_be_saved(client):
    r = post(client, "/api/watchlist", {"symbol": "KO", "notes": "half \ud83d emoji \x00", "tags": ["\ud800x"]})
    assert r.status_code == 201 and r.json["notes"] == "half  emoji " and r.json["tags"] == ["x"]
    assert post(client, "/api/compare", {"tickers": ["AAPL"], "range": []}).status_code == 200


def test_unknown_ids_are_not_a_crash(client):
    for path in ("/api/portfolio/", "/api/trades/", "/api/profiles/"):
        assert client.delete(path + "9" * 25).status_code in (404, 405)
    assert post(client, "/api/scoreboard/backfill", {"symbols": ["AAPL"], "preset_key": ["x"]}).status_code == 404


def test_deeply_nested_json(client):
    r = client.post("/api/restore", data="[" * 100_000, content_type="application/json")
    assert r.status_code == 400


def test_restore_skips_a_hostile_row_and_keeps_the_rest(client):
    r = post(client, "/api/restore", {
        "portfolio": [{"symbol": "KO", "shares": HUGE, "cost_basis": 1}, {"symbol": "KO", "shares": 1, "cost_basis": 1}],
        "profiles": [{"name": "Mine", "preset_key": {"a": 1}}]})
    assert r.status_code == 200 and r.json["counts"]["portfolio"] == 1 and r.json["counts"]["profiles"] == 1
    assert [s["section"] for s in r.json["skipped"]] == ["portfolio"]


def test_restore_that_loses_a_race_changes_nothing(client, monkeypatch):
    real = db.session.flush

    def someone_else_first(*a, **k):
        monkeypatch.setattr(db.session, "flush", real)
        with db.engine.begin() as other:
            other.execute(db.text("INSERT INTO watchlist (symbol) VALUES ('KO')"))
        return real(*a, **k)
    monkeypatch.setattr(db.session, "flush", someone_else_first)
    r = post(client, "/api/restore", {"watchlist": [{"symbol": "KO"}, {"symbol": "F"}]})
    assert r.status_code == 409 and r.json["code"] == "conflict"
    assert [w["symbol"] for w in client.get("/api/watchlist").json] == ["KO"]


def test_import_while_another_tab_adds_the_same_ticker(client, monkeypatch):
    from pgstock.routes import watchlist

    def slow_quotes(syms, max_age):
        with db.engine.begin() as other:
            other.execute(db.text("INSERT INTO watchlist (symbol) VALUES ('KO')"))
        return get_quotes(syms, max_age)
    monkeypatch.setattr(watchlist, "get_quotes", slow_quotes)
    r = post(client, "/api/watchlist/import", {"text": "KO F"})
    assert [x["status"] for x in r.json["results"]] == ["exists", "added"]


# Requests from other sites
def test_other_sites_cannot_trigger_reads(client):
    for site in ("cross-site", "same-site"):
        assert client.get("/api/ai/briefing?force=1", headers={"Sec-Fetch-Site": site}).status_code == 403
    for site in ("same-origin", "none"):
        assert client.get("/api/watchlist", headers={"Sec-Fetch-Site": site}).status_code == 200
    assert client.get("/", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 200      # links to the page still work


def test_password_with_accents(make_app):
    web._failures.clear()
    c = make_app(APP_PASSWORD="contraseña").test_client()
    token = "Bearer contraseña".encode().decode("latin-1")           # how a server hands over a UTF-8 header
    assert c.get("/api/watchlist", headers={"Authorization": token}).status_code == 200
    assert post(c, "/api/login", {"password": "\ud800"}).status_code == 401


def test_a_path_cannot_fake_a_log_line(client, caplog):
    caplog.set_level("INFO", logger="pgstock.requests")
    client.get("/api/validate/x%0AFAKE%20LINE")
    assert all("\n" not in r.getMessage() for r in caplog.records)


def test_6to4_addresses_of_private_hosts_are_refused():
    assert not alerts._public("2002:7f00:1::1") and not alerts._public("2002:c0a8:101::1")
    assert alerts._public("2606:4700:4700::1111")


def test_csv_quote_is_removed_again_on_import(client):
    client.post("/api/portfolio", json={"symbol": "KO", "shares": 1, "cost_basis": 5, "notes": "-10% stop"})
    text = client.get("/api/portfolio/export/csv").get_data(as_text=True)
    assert "'-10% stop" in text
    client.delete("/api/portfolio/1")
    client.post("/api/portfolio/import", json={"text": text})
    assert client.get("/api/portfolio").json[0]["notes"] == "-10% stop"


# Quotes
def test_one_bad_ticker_does_not_stop_the_others(client):
    q = client.post("/api/quote", json={"tickers": ["AAPL", "not a ticker!", {"a": 1}]}).json
    assert q["AAPL"]["price"] > 0 and len(q) == 3
    assert q["not a ticker!"]["code"] == "bad_input" and q["not a ticker!"]["error"]


@pytest.mark.parametrize("mode", ["down", "rate_limited"])
def test_errors_only_mention_old_prices_when_there_are_some(client, mode):
    fake_yahoo.set_mode(mode)
    q = client.post("/api/quote", json={"tickers": ["AAPL"]}).json["AAPL"]
    assert q["error"].startswith("No data.") and "last prices" not in q["error"]
    assert "last prices" not in client.get("/api/chart/AAPL").json["error"]
    assert "last prices" not in client.get("/api/fundamentals/AAPL").json["reason"]
    assert "last prices" in client.get("/api/data-status").json["message"]


def test_prices_under_a_dollar_keep_their_digits():
    assert (round_price(0.12345), round_price(0.0000123456), round_price(12.345), round_price(0)) == (0.1235, 0.00001235, 12.35, 0)
    q = quote_from_bars("X-USD", bars(np.linspace(0.2, 0.1234, 60)))
    assert q["price"] == 0.1234 and q["change"] != 0
    assert _list(pd.Series([0.0000123, 12.345678])) == [0.0000123, 12.3457]
    a = analyze_ticker("X", bars(0.1 + np.cumsum(np.full(300, 0.0005))), DEFAULT_PROFILE)
    assert a["suggested_stop"]["price"] == pytest.approx(a["price"] - a["suggested_stop"]["distance"], rel=1e-3)


def test_alert_on_a_cheap_ticker_uses_the_real_price(ctx, monkeypatch):
    db.session.add(WatchlistItem(symbol="X-USD", alert_direction="below", alert_price=0.124))
    db.session.commit()
    monkeypatch.setattr(market, "daily_many", lambda syms, *a, **k: {
        s: market.Result(bars(np.full(60, 0.1249), end=market.today_et()), datetime.now().astimezone()) for s in syms})
    assert alerts.check_alerts_once() == 0          # it rounded to 0.12 and fired
    event = AlertEvent(symbol="X-USD", direction="below", threshold=0.124, price=0.1239, created_at=datetime.now())
    assert "$0.1239" in alerts.alert_payload(event)["text"]


def test_a_stock_that_stopped_trading_is_not_a_fresh_price(ctx, monkeypatch):
    monkeypatch.setattr(market, "daily_many", lambda syms, *a, **k: {
        s: market.Result(bars(np.full(60, 50.0), end=date.today() - timedelta(days=60)), datetime.now().astimezone()) for s in syms})
    for _ in range(2):                              # from Yahoo, then from the saved copy
        assert get_quotes(["HALT"])["HALT"]["stale"] is True
        assert fresh_prices(["HALT"]) == {}


def test_ticker_details_have_the_company_name(client):
    assert client.post("/api/ticker-details", json={"tickers": ["AAPL"]}).json["AAPL"]["name"] == "Apple Inc."


# Calendars
def calendar_pair():
    days = pd.date_range("2024-01-01", "2026-12-18")
    c = pd.Series(100 * np.exp(np.cumsum(np.random.default_rng(5).normal(0, 0.02, len(days)))), days)
    crypto = pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Volume": 1.0})
    return crypto, crypto[crypto.index.weekday < 5]


def test_risk_keeps_mondays_when_crypto_is_held():
    crypto, stock = calendar_pair()
    r = portfolio_risk({"C": 1, "S": 1}, {"C": crypto.tail(200), "S": stock.tail(140)}, stock, {})
    assert r["observations"] >= 135                 # 4 days in 5 before
    assert r["beta"] == 1.0 and r["correlation_avg"] == 1.0


def test_unfinished_bars_are_dropped(monkeypatch):
    b = bars(np.full(10, 5.0), end="2026-12-18")
    ny = lambda *a: datetime(*a, tzinfo=market.NY)
    for now, last in ((ny(2026, 12, 18, 12), 17), (ny(2026, 12, 18, 17), 18), (ny(2026, 12, 17, 20), 17)):
        monkeypatch.setattr(market, "now_et", lambda now=now: now)
        assert history.finished(b).index[-1].day == last      # in the evening Tokyo is already on the next day


def test_foreign_holdings_get_a_currency_warning(client, monkeypatch):
    client.post("/api/portfolio", json={"symbol": "7203.T", "shares": 100, "cost_basis": 2500})
    monkeypatch.setattr(market, "info_many", lambda syms, *a, **k: {s: {"currency": "JPY"} for s in syms})
    assert any("7203.T is not priced in dollars" in w for w in client.get("/api/portfolio/risk").json["warnings"])


# Backtests
def test_going_from_cash_to_invested_is_full_turnover():
    many = {f"S{i}": bars(50 * np.exp(np.cumsum(np.random.default_rng(i).normal(0, 0.02, 700)))) for i in range(6)}
    r = run_basket(many, bars(np.full(700, 100.0)), top_k=2)
    assert r["rebalances"][0]["turnover"] == 100
    assert all(x["turnover"] <= 100 for x in r["rebalances"])


def test_backtest_says_when_prices_start_later_than_asked(client):
    r = client.post("/api/backtest", json={"symbol": "AAPL", "start": "2010-01-01", "end": "2021-06-01"})
    assert r.status_code == 200 and "Prices for AAPL start on" in r.json["warnings"][0]
    r = client.post("/api/backtest/basket", json={"symbols": ["AAPL", "KO", "F"], "top_k": 1, "start": "2010-01-01"})
    assert "don't go back far enough" in r.json["warnings"][0]


# Text
@pytest.mark.parametrize("sid", engine.STRATEGY_CONFIGS)
@pytest.mark.parametrize("trend", ["bullish", "bearish"])
def test_take_profit_is_reachable(sid, trend):
    exps = [(market.today_et() + timedelta(days=d)).isoformat() for d in (10, 31, 45, 66, 94, 185, 367)]
    t = engine.build_trade({**engine.STRATEGY_CONFIGS[sid], "id": sid}, 190, 0.25, exps, trend)
    plan = generate_options_plan({"ticker": "AAPL", "spot": 190, "suggested_trade": t}, sid)["exit_plan"]
    goal = float(plan.split("$")[1].split(" ")[0].replace(",", ""))
    assert 0 < goal <= (t["max_gain"] or float("inf"))
    if sid == "long_call_put":                      # for a put this said 100% of the stock going to $0
        assert goal == pytest.approx(-t["credit_debit"], abs=1)


def test_hold_stop_is_below_the_price():
    seen = 0
    for seed in range(30):
        a = analyze_ticker("X", bars(100 + np.cumsum(np.random.default_rng(seed).normal(-0.05, 1.0, 300))), DEFAULT_PROFILE)
        side = "short" if a["signal"] == "SELL" else "long"
        assert a["suggested_stop"]["side"] == side
        seen += a["signal"] == "HOLD" and a["weighted_score"] < 0
    assert seen


def test_dates_outside_reason():
    with pytest.raises(validate.ApiError):
        validate.day("0001-01-01")


def test_a_price_from_before_the_close_is_not_saved_as_the_close(ctx, monkeypatch):
    """Prices fetched at 15:50 were still in memory at 16:06, when the day counts as finished"""
    b = market.daily("KO", "2y", 0)
    closes, asked = market.about(b).closes, []
    now = datetime.fromtimestamp(closes + 360, market.NY)
    monkeypatch.setattr(market, "now_et", lambda: now)
    ages = [960, 0]                                                 # fetched ten minutes before the bell, then just now

    def fetch(symbols, span="2y", max_age=300, wait=25):
        asked.append(max_age)
        at = datetime.now(timezone.utc) - timedelta(seconds=ages[min(len(asked), 2) - 1])
        return {s: market.Result(b, at) for s in symbols}
    monkeypatch.setattr(market, "daily_many", fetch)
    assert history.closed_bars(["KO"])["KO"].index[-1] == b.index[-1]
    assert len(asked) == 2 and asked[1] <= 60
    ages[1] = ages[0]                                               # Yahoo is down, so the old ones come back
    assert history.closed_bars(["KO"])["KO"].index[-1] == b.index[-2]
