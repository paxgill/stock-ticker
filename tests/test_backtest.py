import json
import time

import numpy as np
import pytest
from helpers import bars, wavy

from pgstock import backtest as bt
from pgstock import metrics
from pgstock.basket import run_basket
from pgstock.presets import DEFAULT_PROFILE
from pgstock.web import clean_json

HIST = bars(wavy())


@pytest.fixture(scope="module")
def result():
    return bt.run_backtest("SYN", HIST, DEFAULT_PROFILE, start="2022-01-01", end="2023-12-01", cost_bps=5)


def run(monkeypatch, hist, plan, **kwargs):
    """Backtest with made-up signals: {bar index: (signal, stop)}"""
    fake = lambda symbol, h, profile, since=None: [
        {"bar_index": i, "signal": s, "analysis": {"suggested_stop": {"price": stop} if stop else None}}
        for i, (s, stop) in plan.items() if i < len(h)]
    monkeypatch.setattr(bt, "replay_signals", fake)
    return bt.run_backtest("X", hist, DEFAULT_PROFILE, **kwargs)


def test_basics(result):
    s = result["stats"]
    assert "error" not in result
    assert len(result["equity_curve"]) > 100
    assert result["equity_curve"][0]["buy_hold"] == 1.0
    assert s["trades"] > 0
    for t in result["trades"]:
        assert t["exit_idx"] >= t["entry_idx"]
        assert t["exit_price"] > 0 and t["entry_price"] > 0
    assert 0 <= s["hit_rate"] <= 100 and 0 <= s["exposure_pct"] <= 100 and s["max_drawdown_pct"] >= 0


def test_is_fast_enough():
    t = time.time()
    bt.run_backtest("SYN", HIST, DEFAULT_PROFILE, start="2022-01-01")
    assert time.time() - t < 15


def test_open_position_closes_on_the_end_date(monkeypatch):
    # It used to sell on the last bar of all history, years after the end date
    end = str(HIST.index[150].date())
    r = run(monkeypatch, HIST, {100: ("BUY", None)}, start=str(HIST.index[90].date()), end=end)
    trade = r["trades"][-1]
    assert trade["exit_date"] == end and trade["exit_reason"] == "end-of-test"
    assert r["stats"]["exposure_pct"] <= 100
    assert r["stats"]["total_return_pct"] == pytest.approx(trade["return_pct"], abs=0.1)


def test_no_entry_after_the_end_date(monkeypatch):
    r = run(monkeypatch, HIST, {150: ("BUY", None)}, start=str(HIST.index[90].date()), end=str(HIST.index[150].date()))
    assert r["trades"] == []


def test_only_winners_is_valid_json(monkeypatch):
    r = run(monkeypatch, bars(np.linspace(100, 200, 100)), {20: ("BUY", None)})
    assert r["stats"]["profit_factor"] is None and r["stats"]["profit_factor_infinite"] is True
    json.dumps(r, allow_nan=False)


def test_costs_count_in_trades_and_hit_rate(monkeypatch):
    hist = bars([100.0] * 60 + [100.1] * 40)
    plan = {58: ("BUY", None), 70: ("SELL", None)}
    assert run(monkeypatch, hist, plan)["stats"]["hit_rate"] == 100
    r = run(monkeypatch, hist, plan, cost_bps=20)
    assert r["stats"]["hit_rate"] == 0
    assert r["trades"][0]["return_pct"] < 0 < r["trades"][0]["gross_return_pct"]
    assert r["stats"]["total_return_pct"] == pytest.approx(r["trades"][0]["return_pct"], abs=0.06)


def test_stop_works_on_the_entry_day(monkeypatch):
    hist = bars([100.0] * 80)
    hist.iloc[61, hist.columns.get_loc("Low")] = 90
    r = run(monkeypatch, hist, {60: ("BUY", 95.0)})
    t = r["trades"][0]
    assert (t["entry_idx"], t["exit_idx"], t["exit_reason"], t["exit_price"]) == (61, 61, "stop", 95.0)


def test_gap_through_the_stop_sells_at_the_open(monkeypatch):
    hist = bars([100.0] * 80, spread=0.001)
    hist.iloc[65, [hist.columns.get_loc(c) for c in ("Open", "Low", "Close")]] = [80, 79, 81]
    assert run(monkeypatch, hist, {60: ("BUY", 95.0)})["trades"][0]["exit_price"] == 80


def test_no_buy_when_it_opens_below_the_stop(monkeypatch):
    hist = bars([100.0] * 80)
    hist.iloc[61, [hist.columns.get_loc(c) for c in ("Open", "Low")]] = [94, 93]
    assert run(monkeypatch, hist, {60: ("BUY", 95.0)})["trades"] == []


def test_equity_matches_the_trades(result):
    total = np.prod([1 + t["return_pct"] / 100 for t in result["trades"]])
    assert result["equity_curve"][-1]["strategy"] == pytest.approx(total, rel=1e-3)


def test_new_fields(result):
    assert len(result["drawdown_curve"]) == len(result["equity_curve"])
    assert max(result["drawdown_curve"]) <= 0
    assert min(result["drawdown_curve"]) == pytest.approx(-result["metrics"]["strategy"]["max_drawdown"], abs=0.02)
    b = result["bootstrap"]
    assert b["excess_cagr_low"] < b["excess_cagr_high"] and b["sharpe_low"] < b["sharpe_high"] and b["level"] == 90
    assert 0 <= result["psr"] <= 1
    assert any("too few" in w for w in result["warnings"])


# Metrics, checked against numbers worked out by hand
def test_metrics_by_hand():
    r = np.tile([0.01, -0.005], 252)
    curve = np.cumprod(1 + r)
    m = metrics.summary(curve)
    assert m["cagr"] == pytest.approx(((1.01 * 0.995) ** 126 - 1) * 100, abs=0.01)
    assert m["volatility"] == pytest.approx(np.std(r, ddof=1) * np.sqrt(252) * 100, abs=0.01)
    assert m["sharpe"] == pytest.approx(0.0025 / np.std(r, ddof=1) * np.sqrt(252), abs=0.01)
    assert m["sortino"] == pytest.approx(0.0025 / np.sqrt(0.005 ** 2 / 2) * np.sqrt(252), abs=0.01)
    assert m["max_drawdown"] == pytest.approx(0.5)


def test_metrics_edge_cases():
    flat = metrics.summary([1.0] * 300)
    assert flat["cagr"] == 0 and flat["sharpe"] is None and flat["max_drawdown"] == 0
    assert metrics.summary(np.linspace(1, 1.2, 100))["cagr"] is None        # under a year
    assert metrics.summary([])["sharpe"] is None
    assert metrics.psr([0.01] * 10) is None
    assert metrics.bootstrap([0.01] * 10, [0.0] * 10)["sharpe_low"] is None


def test_first_day_loss_counts_as_drawdown():
    assert metrics.summary([0.9, 0.95])["max_drawdown"] == 10


def test_psr_is_a_probability_that_makes_sense():
    rng = np.random.default_rng(0)
    noise = rng.normal(0, 0.01, 500)
    assert metrics.psr(noise - noise.mean()) == pytest.approx(0.5, abs=0.01)
    assert metrics.psr(noise - noise.mean() + 0.002) > 0.99


def test_bootstrap_interval_covers_zero_for_equal_strategies():
    r = np.random.default_rng(1).normal(0.0005, 0.01, 600)
    same = metrics.bootstrap(r, r)
    assert same["excess_cagr_low"] == same["excess_cagr_high"] == 0
    other = metrics.bootstrap(r, np.random.default_rng(2).permutation(r))
    assert other["excess_cagr_low"] < 0 < other["excess_cagr_high"]


# Basket
def basket_data(n=800, names=12):
    rng = np.random.default_rng(5)
    drift = np.linspace(-0.001, 0.002, names)
    data = {f"S{i:02}": bars(100 * np.exp(np.cumsum(rng.normal(drift[i], 0.012, n)))) for i in range(names)}
    return data, bars(100 * np.exp(np.cumsum(rng.normal(0.0004, 0.009, n))))


def test_basket_picks_last_years_winners():
    data, spy = basket_data()
    r = run_basket(data, spy, top_k=3, cost_bps=5)
    assert len(r["dates"]) == len(r["strategy"]) == len(r["equal_weight"]) == len(r["spy"])
    assert all(len(b["holdings"]) == 3 for b in r["rebalances"])
    picks = [h for b in r["rebalances"] for h in b["holdings"]]
    assert np.mean([int(h[1:]) for h in picks]) > 7          # higher numbers drift up more
    months = [b["date"][:7] for b in r["rebalances"]]
    assert len(months) == len(set(months))
    assert "survivorship" in r["warnings"][0]
    json.dumps(clean_json(r), allow_nan=False)


def test_basket_has_no_lookahead():
    data, spy = basket_data()
    cut = 700
    full = run_basket(data, spy, top_k=3)
    short = run_basket({k: v.iloc[:cut] for k, v in data.items()}, spy.iloc[:cut], top_k=3)
    n = len(short["dates"])
    assert full["strategy"][:n] == short["strategy"]
    assert [b["holdings"] for b in full["rebalances"]][:len(short["rebalances"])] == [b["holdings"] for b in short["rebalances"]]


def test_basket_costs_and_vol_target():
    data, spy = basket_data()
    free, dear = run_basket(data, spy, 3), run_basket(data, spy, 3, cost_bps=100)
    assert dear["strategy"][-1] < free["strategy"][-1]
    # The first purchase trades the whole portfolio once
    assert dear["strategy"][0] / free["strategy"][0] == pytest.approx(0.99, abs=1e-4)
    calm = run_basket(data, spy, 3, vol_target=8)
    assert calm["metrics"]["strategy"]["volatility"] < free["metrics"]["strategy"]["volatility"] * 0.8
    assert max(b["invested"] for b in calm["rebalances"]) <= 100


def test_basket_holding_everything_is_equal_weight():
    data, spy = basket_data(names=4)
    r = run_basket(data, spy, top_k=4, cost_bps=10)
    assert r["strategy"] == r["equal_weight"]
    assert any("same as equal weight" in w for w in r["warnings"])


def test_basket_handles_a_newer_stock_and_short_history():
    data, spy = basket_data()
    data["S11"] = data["S11"].tail(300)
    r = run_basket(data, spy, 3)
    assert "error" not in r and all(np.isfinite(r["strategy"]))
    assert "error" in run_basket({k: v.tail(200) for k, v in data.items()}, spy.tail(200), 3)
