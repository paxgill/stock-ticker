"""The preset picker and what it says about each preset"""
import json
import os

import pytest

from pgstock import evidence
from pgstock.presets import PRESETS, SCORES_LIKE, STRATEGY_PRESETS, preset_to_profile

with open(os.path.join(os.path.dirname(__file__), "signal_test_results.json"), encoding="utf-8") as f:
    RESULTS = json.load(f)
NAMES = [p["name"] for p in STRATEGY_PRESETS] + list(PRESETS)
ALL = {**{p["name"]: p for p in STRATEGY_PRESETS}, **{k: preset_to_profile(k) for k in PRESETS}}


def test_shipped_numbers_are_the_test_results():
    assert {k: list(v) for k, v in evidence._BUYS.items()} == RESULTS["buys"]
    assert [list(b) for b in evidence._BINS] == RESULTS["default_bins"]
    assert evidence.TEST["stock_days"] == RESULTS["stock_days"]
    assert {k: v[0] for k, v in RESULTS["scores_like"].items()} == SCORES_LIKE
    assert set(RESULTS["buys"]) == set(NAMES) and len(NAMES) == 19


def test_short_list_has_one_of_each_kind():
    assert all(corr >= 0.9 for _, corr in RESULTS["scores_like"].values())
    assert not set(SCORES_LIKE) & set(SCORES_LIKE.values())          # nothing under More stands for another
    assert len(set(NAMES) - set(SCORES_LIKE)) == 10


@pytest.mark.parametrize("name", NAMES)
def test_every_preset_says_how_it_did(name):
    n, mean, low, high, luck = RESULTS["buys"][name]
    t = evidence.of_preset(name)
    assert (t["n"], t["edge"], t["edge_low"], t["edge_high"]) == (n, mean, low, high)
    assert "no measurable edge" in t["text"] and evidence._amount(low) in t["text"] and evidence._amount(high) in t["text"]
    assert ("22 settings were tried" in t["text"]) is (luck < 0.05)
    assert evidence.of_profile(ALL[name]) == t


def test_the_text_in_plain_words():
    assert evidence.of_preset("Classic Balanced")["text"].endswith(
        "did 0.2% better than the average stock, and the plausible range runs from 0.4% worse to 0.8% better.")


def test_active_profile_gets_its_own_result(client):
    get = lambda: client.get("/api/profiles").json[-1]["tested"]
    swing = next(p for p in client.get("/api/strategies/presets").json["strategies"] if p["name"] == "Swing Trader")
    assert swing["like"] == "Classic Balanced"
    pid = client.post("/api/profiles", json={**swing, "name": "Renamed"}).json["id"]
    assert get()["preset"] == "Swing Trader"
    client.put(f"/api/profiles/{pid}", json={"rsi_oversold": 21})
    assert get() is None
    client.post("/api/profiles/from-preset/mean_reversion_rsi2")
    assert get()["preset"] == "Short-term mean reversion"


def test_research_preset_keeps_its_rules_when_it_comes_from_the_form(client):
    p = {k: v for k, v in preset_to_profile("mean_reversion_rsi2").items() if k != "preset_key"}
    row = client.post("/api/profiles", json={**p, "preset_key": "mean_reversion_rsi2"}).json
    assert row["preset_key"] == "mean_reversion_rsi2"
    assert client.put(f"/api/profiles/{row['id']}", json={"name": "Mine"}).json["preset_key"] == "mean_reversion_rsi2"
    # The same numbers without the key use the ordinary 14-day RSI, which was not the thing tested
    assert client.put(f"/api/profiles/{row['id']}", json={"preset_key": None}).json["preset_key"] is None
    assert client.get("/api/profiles").json[-1]["tested"] is None
    assert client.post("/api/profiles", json={"preset_key": "nope"}).status_code == 400
