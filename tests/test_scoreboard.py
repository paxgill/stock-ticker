"""Scoreboard maths, replay and the time machine"""
from datetime import date, timedelta

import numpy as np
import pytest
from helpers import bars

from pgstock import market
from pgstock import scoreboard as sb
from pgstock import snapshots as snap
from pgstock.models import PricesDaily, SignalSnapshot
from pgstock.presets import DEFAULT_PROFILE
from pgstock.signals import replay_signals


# No lookahead
def test_past_signals_ignore_the_future():
    rng = np.random.default_rng(7)
    full = bars(50 + np.cumsum(np.abs(rng.normal(0.15, 0.6, 300))))
    day = full.index[250].date()
    a, b = (replay_signals("X", h, DEFAULT_PROFILE, as_of=day)[0] for h in (full, full.iloc[:251]))
    assert a["analysis"] is not None
    assert a["analysis"] == b["analysis"] and a["signed_score"] == b["signed_score"]


# Returns
def test_forward_returns_by_hand():
    p = [dict(close=c, open=o) for c, o in ((100, 100), (101, 100.5), (103, 102), (99, 100), (110, 105), (108, 109))]
    fr = sb.forward_returns(p, 0, horizons=[1, 5])
    assert fr[1]["cc"] == pytest.approx(0.01, abs=1e-5) and fr[1]["no"] == pytest.approx(101 / 100.5 - 1, abs=1e-5)
    assert fr[5]["cc"] == pytest.approx(0.08, abs=1e-5) and fr[5]["matured"]
    edge = sb.forward_returns(p, 5, horizons=[1])
    assert edge[1]["matured"] is False and edge[1]["cc"] is None          # not finished yet, not 0


def test_hits():
    assert [sb.hit_absolute(s, r) for s, r in (("BUY", 0.02), ("BUY", -0.02), ("SELL", -0.02), ("SELL", 0.02))] == [1, 0, 1, 0]
    assert sb.hit_absolute("HOLD", 0.05) is None
    assert sb.hit_relative("BUY", 0.01, 0.03) == 0 and sb.hit_relative("BUY", 0.05, 0.03) == 1
    hr = sb.hit_rate([1, 1, 0, None, 1])
    assert hr["rate"] == 75.0 and hr["n"] == 4 and hr["low"] < 75 < hr["high"]
    assert sb.hit_rate([])["rate"] is None
    assert sb.hit_rate([1], 20, 6)["n_effective"] == 1


# IC
def test_ic_of_perfect_reversed_and_random():
    x = list(range(30))
    perfect, reverse = sb.rank_ic(x, [v * 2 for v in x]), sb.rank_ic(x, [-v for v in x])
    assert perfect["ic"] > 0.99 and perfect["interpretation"] == "meaningful" and perfect["verdict"] == "positive"
    assert reverse["ic"] < -0.99 and reverse["interpretation"] == "contrarian" and reverse["verdict"] == "negative"
    rnd = sb.rank_ic(x, list(np.random.default_rng(3).normal(0, 1, 30)))
    assert abs(rnd["ic"]) < 0.45 and rnd["verdict"] == "not_distinguishable" and rnd["interpretation"] == "noise"


def test_cross_sectional_ic():
    up, down = [(i, i / 10) for i in range(1, 6)], [(i, i / 10) for i in range(5, 0, -1)]
    xs = sb.cross_sectional_ic({"d1": up, "d2": down})
    assert xs["ic"] > 0.99 and xs["n_dates"] == 2 and xs["verdict"] == "too_few"
    assert sb.cross_sectional_ic({"d1": [(1, 0.1), (2, 0.2)]})["ic"] is None      # under 5 tickers gets skipped
    assert sb.cross_sectional_ic({d: up for d in range(200)}, 20)["verdict"] == "positive"


def test_overlapping_returns_shrink_the_sample():
    assert sb.effective_n(104, 20) == 5 and sb.effective_n(104, 1) == 104 and sb.effective_n(3, 20) == 1
    x = list(range(60))
    assert sb.rank_ic(x, x, 20)["verdict"] == "too_few"          # 3 separate months can't show anything


@pytest.mark.parametrize("horizon", [5, 20])
def test_random_scores_are_rarely_called_meaningful(horizon):
    """It used to call about 70% of pure noise meaningful or contrarian"""
    rng, wrong, trials = np.random.default_rng(1), 0, 150
    for _ in range(trials):
        days, names = 126 + horizon, 8
        prices = np.exp(np.cumsum(rng.normal(0, 0.02, (days, names)), axis=0))
        scores = np.cumsum(rng.normal(0, 1, (days, names)), axis=0) * 0.2 + rng.normal(0, 1, (days, names))
        fwd = prices[horizon:] / prices[:-horizon] - 1
        xs = sb.cross_sectional_ic({t: list(zip(scores[t], fwd[t])) for t in range(len(fwd))}, horizon)
        wrong += xs["verdict"] in ("positive", "negative")
    assert wrong / trials < 0.15


# Database and routes
@pytest.fixture
def filled(client):
    for s in ("AAPL", "SPLT"):
        client.post("/api/watchlist", json={"symbol": s})
    r = client.post("/api/scoreboard/backfill", json={"lookback_days": 180})
    assert r.status_code == 200 and r.json["created"] > 200
    return client


def test_backfill_twice_adds_nothing(filled, app):
    with app.app_context():
        n = SignalSnapshot.query.count()
    assert filled.post("/api/scoreboard/backfill", json={"lookback_days": 180}).json["created"] == 0
    with app.app_context():
        assert SignalSnapshot.query.count() == n
        # Every signal had a full year behind it, so they all come from the same engine
        assert SignalSnapshot.query.filter_by(had_ma200=False).count() == 0


def test_scoreboard(filled):
    j = filled.get("/api/scoreboard?horizon=20&benchmark=spy").json
    assert not j["empty"] and {"cross_sectional_ic", "per_ticker", "by_regime", "by_type"} <= set(j)
    assert all("n" in p for p in j["per_ticker"])
    for h in ("1", "5", "10", "20"):
        assert {"n_effective", "ic_low", "ic_high", "verdict"} <= set(j["cross_sectional_ic"][h])
    assert len(filled.get("/api/scoreboard/AAPL").json["timeline"]) > 0
    assert filled.get("/api/scoreboard?horizon=foo").status_code == 400


def test_scoreboard_empty(client):
    assert client.get("/api/scoreboard").json["empty"] is True


def test_time_machine_matches_the_saved_signal(filled, app):
    day = (date.today() - timedelta(days=60)).isoformat()
    tm = filled.get(f"/api/timemachine/AAPL?as_of={day}").json
    assert {"outcome", "availability", "price_disclosure", "context"} <= set(tm)
    saved = next(s for s in filled.get("/api/scoreboard/AAPL").json["timeline"] if s["snapshot_date"] == tm["as_of"])
    a = tm["analysis"]
    assert (saved["signal"], saved["confidence"], saved["regime"]) == (a["signal"], a["confidence"], a["regime"]["label"])
    assert "20" in tm["outcome"]["horizons"] and len(tm["outcome"]["verdict"]) > 10
    assert isinstance(tm["context"], list)


def test_time_machine_has_an_outcome_for_dates_older_than_the_saved_prices(filled):
    day = (date.today() - timedelta(days=900)).isoformat()
    tm = filled.get(f"/api/timemachine/AAPL?as_of={day}").json
    assert tm["outcome"]["horizons"]["20"]["cc"] is not None and tm["outcome"]["horizons"]["20"]["spy_cc"] is not None


def test_time_machine_edges(client):
    early = market.daily("NEWCO").index[24].date().isoformat()
    tm = client.get(f"/api/timemachine/NEWCO?as_of={early}").json
    assert tm["availability"]["had_ma200"] is False
    assert any("MA200" in u["signal"] for u in tm["availability"]["unavailable"])
    assert client.get("/api/timemachine/ZZZNOPE?as_of=2024-01-01").status_code == 404
    assert client.get("/api/timemachine/AAPL").status_code == 400
    assert client.get("/api/timemachine/AAPL?as_of=foo").status_code == 400
    assert client.get("/api/timemachine/AAPL?as_of=1950-01-01").json["analysis"] is None


def test_price_disclosure():
    assert snap._price_disclosure({"price_close_adj": 25, "price_close_raw": 100})["corporate_action"] is True
    assert snap._price_disclosure({"price_close_adj": 99.9, "price_close_raw": 100})["corporate_action"] is False


def test_saved_prices_are_rescaled_after_a_split(ctx):
    old = bars([100.0] * 300)
    snap.upsert_prices("X", old)
    after = bars([100.0] * 300) / 4                   # everything restated for a 4:1 split
    snap.upsert_prices("X", after.tail(50))
    assert {round(p["close"], 6) for p in snap.prices_list("X")} == {25.0}
    assert PricesDaily.query.count() == 300


def test_unfinished_day_is_not_saved(monkeypatch):
    from datetime import datetime

    from pgstock import history
    h = bars([1, 2, 3], end="2026-12-21")
    monkeypatch.setattr(market, "now_et", lambda: datetime(2026, 12, 21, 11, 0, tzinfo=market.NY))
    assert len(history.finished(h)) == 2
    monkeypatch.setattr(market, "now_et", lambda: datetime(2026, 12, 21, 16, 30, tzinfo=market.NY))
    assert len(history.finished(h)) == 3
