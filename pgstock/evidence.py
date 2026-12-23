"""What happened after past scores, from a test on stocks picked at random instead of by hand.

435 US stocks, every day from January 2019 to December 2026. The rules, the settings and the
way of measuring were written down before these years were looked at. Every score used only
prices known by then, and every return starts at the next open. The ranges are 95% and come
from resampling whole quarters, because stocks move together and 20-day returns overlap.
"""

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
