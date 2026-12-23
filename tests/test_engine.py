import numpy as np
import pytest
from helpers import bars, wavy

from pgstock.narratives import generate_market_summary, generate_trade_description
from pgstock.presets import DEFAULT_PROFILE, PRESETS, STRATEGY_PRESETS, preset_to_profile
from pgstock.signals import analyze_ticker, detect_regime, replay_signals


def steps(seed=42, n=300):
    return np.cumsum(np.abs(np.random.default_rng(seed).normal(0.25, 0.15, n)))


UPTREND, DOWNTREND = bars(50 + steps()), bars(150 - steps())


def test_uptrend():
    regime = detect_regime(UPTREND)
    assert regime["trending"] and regime["direction"] == "up"
    a = analyze_ticker("UP", UPTREND, DEFAULT_PROFILE)
    assert a["signal"] in ("BUY", "HOLD")
    assert a["suggested_stop"]["side"] == "long"


def test_range():
    flat = bars(100 + np.random.default_rng(42).normal(0, 1.0, 300))
    regime = detect_regime(flat)
    assert not regime["trending"]
    assert regime["family_mult"]["oscillator"] >= 1.0


def test_no_buy_against_a_downtrend():
    assert detect_regime(DOWNTREND)["direction"] == "down"
    assert analyze_ticker("DN", DOWNTREND, DEFAULT_PROFILE)["signal"] != "BUY"


def test_buy_or_sell_needs_two_families():
    for seed in range(12):
        a = analyze_ticker("W", bars(100 + np.cumsum(np.random.default_rng(seed).normal(0, 1.2, 300))), DEFAULT_PROFILE)
        if a["signal"] != "HOLD":
            assert a["confirmations"]["families_agreeing"] >= 2


def test_result_has_what_the_page_needs():
    a = analyze_ticker("UP", UPTREND, DEFAULT_PROFILE)
    assert {"symbol", "signal", "confidence", "reasoning", "signals", "price", "thresholds", "rvol", "rvol_tier"} <= set(a)
    assert all({"direction", "name", "reason"} <= set(s) for s in a["signals"])
    assert "advice" in a["disclaimer"].lower()


@pytest.mark.parametrize("key", PRESETS)
def test_preset_weights(key):
    p = preset_to_profile(key)
    assert p["ma_weight"] + p["momentum_weight"] + p["volume_weight"] + p["rsi_weight"] == pytest.approx(1)
    assert p["preset_key"] == key


def test_same_answer_however_much_history_is_loaded():
    # The live signal used 1 year and the backtest 3, so they scored differently
    long = bars(wavy())
    assert analyze_ticker("X", long, DEFAULT_PROFILE) == analyze_ticker("X", long.tail(300), DEFAULT_PROFILE)
    assert analyze_ticker("X", long, DEFAULT_PROFILE) == replay_signals("X", long, DEFAULT_PROFILE)[-1]["analysis"]


# Presets do what their text says
def test_mean_reversion_preset_uses_rsi2_and_the_200_day_gate():
    profile = preset_to_profile("mean_reversion_rsi2")
    dip = np.r_[np.linspace(100, 200, 296), 197, 193, 189, 184]
    a = analyze_ticker("X", bars(dip), profile)
    rsi = next(s for s in a["signals"] if s["name"] == "RSI")
    assert "RSI(2)" in rsi["reason"] and rsi["rsi"] < 10
    for seed in range(40):
        c = 100 + np.cumsum(np.random.default_rng(seed).normal(-0.05, 1.5, 300))
        a = analyze_ticker("X", bars(np.maximum(c, 5)), profile)
        if a["price"] <= np.mean(np.maximum(c, 5)[-200:]):
            assert a["signal"] != "BUY"


def test_presets_make_no_performance_claims():
    assert {p["expected_return"] for p in STRATEGY_PRESETS} == {"Not tested"}
    assert "Requires a fundamental screen" not in PRESETS["quality_value"]["believes"]
    assert "penalize" not in PRESETS["low_vol_income"]["believes"]


# Descriptions
def test_description_only_quotes_the_engine():
    for hist in (UPTREND, DOWNTREND, bars(wavy())):
        a = analyze_ticker("X", hist, DEFAULT_PROFILE)
        text = generate_trade_description(a)
        assert "oversold territory" not in text and "overbought territory" not in text
        assert any(s["reason"].rstrip(".") in text for s in a["signals"])


def test_low_score_sell_is_strong():
    a = {"symbol": "X", "signal": "SELL", "confidence": 12, "thresholds": {"buy": 65, "sell": 35}}
    assert "strong SELL" in generate_trade_description(a)
    assert "borderline SELL" in generate_trade_description({**a, "confidence": 34})


def test_market_summary_says_only_what_the_numbers_say():
    text = generate_market_summary({"^GSPC": {"pct": 0.8, "date": "2026-01-09"}, "^DJI": {"pct": -0.5, "date": "2026-01-09"}})
    assert text.startswith("On Friday, January 9") and "mixed" in text
    assert "unavailable" in generate_market_summary({})
