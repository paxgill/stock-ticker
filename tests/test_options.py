import json
import math
from datetime import date, timedelta

import pytest

from pgstock import market
from pgstock import options as opt
from pgstock.narratives import generate_options_plan

SPOT, IV = 190.0, 0.25


def exps(*days):
    return [(market.today_et() + timedelta(days=d)).isoformat() for d in days]


EXPS = exps(3, 10, 17, 31, 45, 66, 94, 185, 367)


def trade(sid, spot=SPOT, iv=IV, expirations=EXPS, trend="bullish", **kw):
    return opt.build_trade({**opt.STRATEGY_CONFIGS[sid], "id": sid}, spot, iv, expirations, trend, **kw)


def plan(sid, t):
    return generate_options_plan({"ticker": "AAPL", "spot": SPOT, "suggested_trade": t}, sid)


def brute(t, hi=5000):
    """Payoff at expiration worked out separately, on a fine grid"""
    cost = sum((1 if l["action"] == "BUY" else -1) * l["qty"] * l["price"] for l in t["legs"])
    grid = [i * 0.5 for i in range(int(hi * 2) + 1)]

    def pnl(s):
        v = sum((1 if l["action"] == "BUY" else -1) * l["qty"] *
                max(0, s - l["strike"] if l["type"] == "CALL" else l["strike"] - s) for l in t["legs"])
        return (v - cost) * 100
    return grid, [pnl(s) for s in grid]


SINGLE = [s for s in opt.STRATEGY_CONFIGS if s not in opt.TWO_EXPIRY]


@pytest.mark.parametrize("sid", SINGLE)
def test_gain_loss_and_breakevens_match_the_payoff(sid):
    t = trade(sid)
    grid, values = brute(t)
    if not t["max_gain_unlimited"]:
        assert t["max_gain"] == pytest.approx(max(values), abs=0.02)
    if not t["max_loss_unlimited"]:
        assert t["max_loss"] == pytest.approx(-min(values), abs=0.02)
    crossings = [grid[i] for i in range(1, len(grid)) if values[i - 1] * values[i] < 0]
    assert len(crossings) == len(t["breakevens"])
    for found, real in zip(t["breakevens"], crossings):
        assert abs(found - real) <= 0.5
    assert t["payoff_note"] is None


def test_unlimited_flags():
    assert {s for s in opt.STRATEGY_CONFIGS if trade(s)["max_loss_unlimited"]} == {"short_strangle", "short_straddle"}
    assert {s for s in opt.STRATEGY_CONFIGS if trade(s)["max_gain_unlimited"]} == {"long_call_put"}
    assert trade("short_straddle")["max_loss"] is None


@pytest.mark.parametrize("sid", sorted(opt.TWO_EXPIRY))
def test_two_expiry_trades(sid):
    t = trade(sid)
    short = next(l for l in t["legs"] if l["action"] == "SELL")
    long = next(l for l in t["legs"] if l["action"] == "BUY")
    assert short["expiry"] < long["expiry"] and t["expiry"] == short["expiry"]
    assert t["payoff_note"] and not t["max_gain_unlimited"] and not t["max_loss_unlimited"]
    paid = -t["credit_debit"]
    assert 0 < t["max_loss"] <= paid + 0.02
    # The best result is at the short strike, where the long leg still has time value
    left = (date.fromisoformat(long["expiry"]) - date.fromisoformat(short["expiry"])).days / 365
    best = opt.bs_greeks(short["strike"], long["strike"], left, 0.05, IV, "call")["price"] * 100 - paid
    assert t["max_gain"] == pytest.approx(best, abs=2)


# Each strategy is the trade its description says
def test_put_ratio_buys_one_and_sells_two_lower():
    buy, sell = trade("put_ratio_spread")["legs"]
    assert (buy["action"], buy["qty"], sell["action"], sell["qty"]) == ("BUY", 1, "SELL", 2)
    assert buy["strike"] > sell["strike"]


def test_diagonal_has_two_strikes_and_pmcc_sells_about_30_days_out():
    legs = trade("diagonal_spread")["legs"]
    assert legs[0]["strike"] != legs[1]["strike"]
    t = trade("pmcc")
    assert 20 <= t["dte"] <= 45 and t["long_dte"] >= 180


def test_long_call_or_put_is_one_leg_following_the_trend():
    assert [l["type"] for l in trade("long_call_put", trend="bullish")["legs"]] == ["CALL"]
    assert [l["type"] for l in trade("long_call_put", trend="bearish")["legs"]] == ["PUT"]


@pytest.mark.parametrize("spot", [3, 12, 45, 190, 740, 5200])
@pytest.mark.parametrize("sid", opt.STRATEGY_CONFIGS)
def test_every_price_range(sid, spot):
    t = trade(sid, spot=spot)
    if t:
        json.dumps(t, allow_nan=False)
        assert plan(sid, t)["summary"]
        assert all(l["strike"] > 0 for l in t["legs"])


# Plan text
def test_plan_never_says_unlimited_for_a_calendar():
    for sid in ("calendar_spread", "diagonal_spread", "pmcc"):
        p = plan(sid, trade(sid))
        assert "nlimited" not in p["max_gain_note"] and "No cap" not in p["max_gain_note"]


def test_plan_breakevens_are_the_real_ones():
    for sid in opt.STRATEGY_CONFIGS:
        t = trade(sid)
        text = plan(sid, t)["breakeven"]
        assert all(f"${b:,.2f}" in text for b in t["breakevens"]), (sid, text)


def test_jade_lizard_only_claims_no_upside_risk_when_true():
    low, high = trade("jade_lizard", iv=0.25), trade("jade_lizard", iv=0.9)
    assert "big rally loses" in plan("jade_lizard", low)["summary"]
    assert "a rally can't lose money" in plan("jade_lizard", high)["summary"]
    assert high["payoff"]["pnl"][-1] >= 0 > low["payoff"]["pnl"][-1]


# Expirations
def test_dte_limits():
    assert 60 <= trade("iron_condor", dte_min=60, dte_max=70)["dte"] <= 70
    assert trade("iron_condor", dte_min=100, dte_max=120) is None
    assert 90 <= trade("calendar_spread", dte_min=90, dte_max=100)["long_dte"] <= 100
    assert trade("iron_condor", expirations=[]) is None
    assert trade("calendar_spread", expirations=exps(30)) is None


# Black-Scholes
def test_black_scholes_put_call_parity_and_known_value():
    c, p = (opt.bs_greeks(100, 100, 1, 0.05, 0.2, k) for k in ("call", "put"))
    assert c["price"] == pytest.approx(10.4506, abs=1e-3)
    assert c["price"] - p["price"] == pytest.approx(100 - 100 * math.exp(-0.05), abs=1e-3)


# Routes
def test_routes(client):
    client.post("/api/watchlist", json={"symbol": "AAPL"})
    assert len(client.get("/api/options/signals/strategies").json) == 15
    e = client.get("/api/options/expirations/aapl").json["expirations"]
    chain = client.get(f"/api/options/chain/AAPL/{e[2]}").json
    assert chain["calls"] and all(isinstance(r["volume"], int) for r in chain["calls"] + chain["puts"])
    s = client.get("/api/options/summary/AAPL").json
    assert s["total_call_oi"] > 0 and s["max_pain"] > 0
    assert client.get("/api/options/summary/NEWCO").status_code == 404
    assert client.get("/api/options/chain/AAPL/2026-1-1").status_code == 400
    assert client.get("/api/options/chain/AAPL/2001-01-01").status_code == 404


@pytest.mark.parametrize("sid", opt.STRATEGY_CONFIGS)
def test_recommend_every_strategy(client, sid):
    r = client.get(f"/api/options/signals/recommend/{sid}?tickers=AAPL,NEWCO,ZZZZ").json
    assert {x["ticker"] for x in r} == {"AAPL", "NEWCO"}
    good = next(x for x in r if x["ticker"] == "AAPL")
    t = good["suggested_trade"]
    assert t["payoff"]["prices"] and len(t["payoff"]["prices"]) == len(t["payoff"]["pnl"])
    assert good["plain_english_plan"]["order_lines"] and "earnings_risk" in good
    none = next(x for x in r if x["ticker"] == "NEWCO")
    assert none["suggested_trade"] is None and none["trade_note"] and none["signal"] != "OPEN" and none["current_iv"] is None


def test_overrides_change_the_trade(client):
    url = "/api/options/signals/recommend/iron_condor?tickers=AAPL&"
    t = client.get(url + "dte_min=60&dte_max=70&take_profit=35").json[0]["suggested_trade"]
    assert 60 <= t["dte"] <= 70 and t["profit_target_pct"] == 35
    assert client.get(url + "dte_min=100&dte_max=110").json[0]["trade_note"] == "No expiration fits the days you asked for."
    for bad in ("dte_min=x", "dte_min=50&dte_max=20", "take_profit=0", "rsi_signal=nope"):
        assert client.get(url + bad).status_code == 400
    assert client.get("/api/options/signals/recommend/nope").status_code == 404
    assert len(client.get("/api/options/signals/scan?strategy_id=bull_put_spread&top_n=1&tickers=AAPL,MSFT").json) <= 1


def test_ma200_is_used_for_the_trend(client):
    # Only 6 months were loaded, so the 200-day branch could never run
    r = client.get("/api/options/signals/recommend/bull_put_spread?tickers=NVDA").json[0]
    assert "Price above MA200 — uptrend confirmed" in r["reasons"]


def test_earnings_warning(client):
    seen = [r["earnings_risk"] for s in ("AAPL", "MSFT", "NVDA", "TSLA", "AMD", "KO", "F", "JPM")
            for r in client.get(f"/api/options/signals/recommend/iron_condor?tickers={s}").json]
    assert True in seen and False in seen
