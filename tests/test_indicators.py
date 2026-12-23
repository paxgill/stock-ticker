import numpy as np
import pandas as pd
import pytest

from pgstock import indicators as ind

UP = pd.Series(np.arange(1, 60, dtype=float))
DOWN = pd.Series(np.arange(60, 1, -1, dtype=float))


def test_rsi_matches_textbook_wilder():
    # Wilder's own example, repeated so both versions have time to settle
    p = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08,
         45.89, 46.03, 45.61, 46.28, 46.28, 46.00, 46.03, 46.41, 46.22, 45.64]
    s = pd.Series(np.r_[p, p[::-1], p, p[::-1], p])
    delta = s.diff()
    rs = (ind.wilder_ema_seeded(delta.clip(lower=0), 14) / ind.wilder_ema_seeded((-delta).clip(lower=0), 14))
    textbook = 100 - 100 / (1 + rs)
    assert (ind.wilder_rsi(s, 14) - textbook).tail(20).abs().max() < 0.5


def test_rsi_extremes():
    assert ind.wilder_rsi(UP, 14).iloc[-1] > 99
    assert ind.wilder_rsi(DOWN, 14).iloc[-1] < 1


def test_rsi_of_a_flat_price_is_neutral():
    assert ind.wilder_rsi(pd.Series([50.0] * 40), 14).iloc[-1] == 50


def test_rsi_needs_enough_bars():
    assert ind.wilder_rsi(UP.head(10), 14).isna().all()


def test_atr():
    high = pd.Series([10, 11, 12, 11, 13, 14, 13, 15, 16, 15, 17, 18, 17, 19, 20, 21])
    a = ind.atr(high, high - 2, high - 1, 14).iloc[-1]
    assert 1.5 <= a <= 4.0           # the true range is 2 or 3 every day


def test_adx_and_macd_on_a_clean_trend():
    trend = pd.Series(np.linspace(10, 50, 80))
    adx = ind.adx(trend + 0.5, trend - 0.5, trend, 14)
    assert adx["adx"].iloc[-1] > 25
    assert adx["plus_di"].iloc[-1] > adx["minus_di"].iloc[-1]
    assert ind.macd(trend)["macd"].iloc[-1] > 0


def test_bollinger_stays_in_range():
    pct_b = ind.bollinger(pd.Series(100 + np.sin(np.arange(60) / 3.0) * 2))["pct_b"].dropna()
    assert pct_b.between(-0.5, 1.5).all()


def test_obv_slope_sign_and_size():
    vol = pd.Series(np.full(59, 1000.0))
    assert ind.obv_slope(UP, vol) == pytest.approx(1)
    assert ind.obv_slope(DOWN, vol) == pytest.approx(-1)
    assert ind.obv_slope(UP, vol * 0) == 0


def test_obv_slope_ignores_older_history():
    rng = np.random.default_rng(0)
    c = pd.Series(100 + np.cumsum(rng.normal(0, 1, 500)))
    v = pd.Series(rng.uniform(1e6, 3e6, 500))
    slopes = [ind.obv_slope(c.tail(n), v.tail(n)) for n in (30, 60, 120, 250, 500)]
    assert max(slopes) - min(slopes) < 1e-9


def test_momentum_12_1():
    s = pd.Series(np.linspace(50, 150, 300))
    assert ind.momentum_12_1(s) == pytest.approx((s.iloc[-22] / s.iloc[-253] - 1) * 100)
    assert ind.momentum_12_1(pd.Series(np.arange(50))) is None


def test_high_low_distance():
    d = ind.high_low_distance(pd.Series(np.linspace(50, 150, 300)))
    assert d["pct_from_high"] <= 0 <= d["pct_from_low"]
