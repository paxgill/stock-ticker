"""What happened after past scores, from a test on stocks picked at random instead of by hand.

435 US stocks, every day from January 2019 to December 2026. The rules, the settings and the
way of measuring were written down before these years were looked at. Every score used only
prices known by then, and every return starts at the next open. The ranges are 95% and come
from resampling whole quarters, because stocks move together and 20-day returns overlap.
"""

from .presets import DEFAULT_PROFILE, PRESETS, STRATEGY_PRESETS
from .signals import PRESET_RULES

TEST = {"stocks": 435, "stock_days": 699373, "start": "2019-01-02", "end": "2026-12-22", "days": 20,
        "settings_tried": 22, "went_up": 54.0}

# Lowest score, stock-days, percent that went up within a range, and the average return above or
# below all the other stocks on the same day, in percent, within a range. Default settings.
_BINS = (
    (20, 2779, 53.5, 48.5, 59.8, 0.21, -1.19, 1.76),
    (30, 50118, 54.5, 50.7, 58.7, -0.20, -0.73, 0.29),
    (40, 225167, 54.3, 50.2, 58.4, -0.17, -0.33, -0.01),
    (50, 302913, 53.9, 50.3, 57.6, 0.09, -0.04, 0.21),
    (60, 102442, 53.5, 50.1, 56.7, 0.17, -0.13, 0.47),
    (70, 15815, 53.1, 49.4, 56.7, 0.33, -0.53, 1.15),
    (80, 139, 52.5, 41.1, 64.0, -4.14, -8.89, 0.66),
)
# The same test for each preset: stock-days it rated BUY, how those did against all stocks on the same
# day within a range, in percent, and the chance of that by luck before counting how many were tried.
# tests/signal_test_results.json has these numbers as the test wrote them.
_BUYS = {
    "Classic Balanced": (50066, 0.22, -0.39, 0.76, 0.458),
    "momentum_12_1": (332268, 0.08, -0.12, 0.3, 0.442),
    "mean_reversion_rsi2": (126687, 0.25, 0.0, 0.49, 0.043),
    "trend_following": (323589, 0.11, -0.11, 0.33, 0.315),
    "quality_value": (117922, 0.2, -0.17, 0.54, 0.272),
    "low_vol_income": (3299, 0.17, -1.23, 1.57, 0.811),
    "Golden Cross Hunter": (250929, 0.17, -0.04, 0.39, 0.113),
    "Swing Trader": (60401, 0.22, -0.3, 0.74, 0.42),
    "Trend Following": (278782, 0.12, -0.09, 0.36, 0.284),
    "Momentum Surfer": (270038, 0.11, -0.15, 0.35, 0.394),
    "Volume Breakout": (151552, 0.22, -0.07, 0.51, 0.141),
    "RSI Mean Reversion": (30743, 0.36, -0.0, 0.73, 0.055),
    "Oversold Bounce": (22741, 0.37, -0.03, 0.75, 0.067),
    "Earnings Season": (239523, 0.18, -0.06, 0.41, 0.135),
    "Sector Rotation": (85680, 0.27, -0.25, 0.7, 0.262),
    "Conservative Long-Term": (8024, 0.39, -0.79, 1.51, 0.509),
    "Tactical Asset Allocation": (9225, 0.64, -0.51, 1.76, 0.274),
    "High Frequency Scalp": (172764, 0.27, 0.05, 0.49, 0.018),
    "Volatility Filter": (146971, 0.28, -0.01, 0.55, 0.039),
}
_KEYS = ("from", "n", "up", "up_low", "up_high", "edge", "edge_low", "edge_high")

SUMMARY = ("No measurable edge. Over the next 20 days, stocks rated BUY did 0.2% better than the average stock on the "
           "same day, and the plausible range runs from 0.4% worse to 0.8% better. High scores went up about as often as "
           "low ones. None of the 22 settings stood out once you count how many were tried.")
CAUTION = ("These are companies that still exist today, so the ones that failed are missing, and stocks as a group went up "
           "a lot in these years. A real edge of 0.6% over 20 days would be missed about half the time. It would take about "
           "0.8% to be found four times in five, and more after counting every setting tried.")


def table() -> dict:
    """Every group of scores, for the default settings"""
    return {**TEST, "summary": SUMMARY, "caution": CAUTION,
            "scores": [{**dict(zip(_KEYS, row)), "to": row[0] + 9} for row in _BINS]}


def after(score) -> dict | None:
    """What happened after scores in the same group of ten, or None if there were too few"""
    row = next((r for r in _BINS if r[0] <= score < r[0] + 10), None)
    if row is None or row[1] < 1000:
        return None
    return {**dict(zip(_KEYS, row)), "to": row[0] + 9, "days": TEST["days"], "went_up": TEST["went_up"]}


NONE_BETTER = "No preset was reliably better than another."
_NOTES = ("name", "horizon", "max_trades_per_day", "preset_key")          # fields the engine doesn't score with


def _amount(x) -> str:
    return "about the same" if abs(x) < 0.05 else f"{abs(x):.1f}% {'better' if x > 0 else 'worse'}"


def of_preset(name) -> dict | None:
    """How a preset did, by its name in the picker or its key"""
    if name not in _BUYS:
        return None
    n, mean, low, high, luck = _BUYS[name]
    text = (f"In a test on {TEST['stocks']} US stocks from 2019 to 2026, this preset had no measurable edge over the next "
            f"{TEST['days']} days. The stocks it rated Buy did {_amount(mean)} {'as' if abs(mean) < 0.05 else 'than'} the average stock, "
            f"and the plausible range runs from {_amount(low)} to {_amount(high)}.")
    if luck < 0.05:
        text += f" Alone that looks like something, but not once you count that {TEST['settings_tried']} settings were tried."
    return {"preset": PRESETS[name]["name"] if name in PRESETS else name, "text": text, "n": n, "edge": mean, "edge_low": low, "edge_high": high}


def of_profile(profile: dict | None) -> dict | None:
    """How these settings did, or None if they aren't exactly a preset. No profile means the defaults."""
    profile = profile or DEFAULT_PROFILE
    rules = lambda key: PRESET_RULES.get(key)
    for name, preset in [*((p["name"], p) for p in STRATEGY_PRESETS), *PRESETS.items()]:
        if rules(profile.get("preset_key")) == rules(name) and all(profile.get(k) == preset[k] for k in DEFAULT_PROFILE if k not in _NOTES):
            return of_preset(name)
    return None
