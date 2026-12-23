"""Data for the price chart. Moving averages are always in days, whatever the candles are."""
import pandas as pd

from . import market
from .indicators import round_price, sma

RANGES = {"1W": ("1mo", 7), "1M": ("1mo", 31), "3M": ("3mo", 92), "6M": ("6mo", 183),
          "1Y": ("1y", 366), "3Y": ("3y", 1096), "5Y": ("5y", 1827)}
AVERAGES = (20, 50, 200)


def _list(series, digits=4):
    return [(round(float(v), digits) if abs(v) >= 1 else float(f"{v:.6g}")) if pd.notna(v) else None for v in series]


def crosses(closes, averages, dates) -> list:
    """Golden and death crosses, where MA50 crosses MA200, on the given dates"""
    diff = (averages[50] - averages[200]).dropna()
    before = diff.shift(1)
    out = []
    for when in diff.index[((before < 0) & (diff >= 0)) | ((before > 0) & (diff <= 0))]:
        golden = before[when] < 0
        # A weekly chart has no candle for most days, so use the one that contains it
        spot = dates.searchsorted(when, side="left")
        if when >= dates[0] - pd.Timedelta(days=6) and spot < len(dates):
            out.append({"date": dates[spot].date().isoformat(), "type": "golden_cross" if golden else "death_cross",
                        "label": "☀ Golden Cross" if golden else "☽ Death Cross", "price": round_price(float(closes[when]))})
    return out


def convergence(closes, averages) -> list:
    """Averages getting closer together. Bullish means the faster one is below and rising
    toward the slower one, so it could cross up.
    """
    out = []
    for fast, slow, back, shrink in ((20, 50, 5, 0.8), (50, 200, 10, 0.85)):
        f, s = averages[fast].dropna(), averages[slow].dropna()
        if len(s) <= back:
            continue
        now, then = float(f.iloc[-1] - s.iloc[-1]), float(f.iloc[-1 - back] - s.iloc[-1 - back])
        if then == 0 or now * then < 0 or abs(now) >= abs(then) * shrink:
            continue
        rising = f.iloc[-1] > f.iloc[-1 - back]
        direction = "bullish" if now < 0 and rising else "bearish" if now > 0 and not rising else "neutral"
        out.append({"type": f"ma{fast}_ma{slow}", "label": f"MA{fast}→MA{slow} Converging",
                    "gap_pct": round(abs(now) / float(closes.iloc[-1]) * 100, 2), "direction": direction})
    return out


def is_strong_buy(fund: dict, converging: list) -> bool:
    """Growing sales and profit, with an average about to cross up"""
    if not any(c["direction"] == "bullish" for c in converging):
        return False
    if fund.get("data_source") == "fmp" and fund.get("revenue_3q_growth") is not None:
        return all(fund.get(k) is True for k in ("revenue_3q_growth", "earnings_3q_growth", "fcf_positive"))
    return all((fund.get(k) or 0) > 0 for k in ("revenue_growth", "earnings_growth"))


def build_chart(symbol: str, rng: str) -> dict | None:
    """Everything except the fundamentals, or None without prices"""
    days = RANGES[rng][1]
    span = "10y" if days > 1500 else "5y" if days > 400 else "2y"      # extra history to start MA200
    got = market.daily_many([symbol], span).get(symbol)
    if got is None:
        return None
    daily = got.value
    closes = daily["Close"]
    averages = {n: sma(closes, n) for n in AVERAGES}
    last = daily.index[-1]
    if rng == "1W":
        bars = market.hourly(symbol)
        if bars is None:
            return None
        labels = [d.strftime("%Y-%m-%d %H:%M") for d in bars.index]
        shown = {n: a.reindex(bars.index.normalize(), method="ffill") for n, a in averages.items()}
        dates = pd.DatetimeIndex(bars.index.normalize().unique())
    else:
        bars = daily[daily.index > last - pd.Timedelta(days=days)]
        if days > 400:
            # One candle a week, dated by its last trading day
            week = bars.index.to_period("W-FRI")
            stamp = bars.index.to_series().groupby(week).last()
            bars = bars.groupby(week).agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"})
            bars.index = pd.DatetimeIndex(stamp.values)
        labels = [d.date().isoformat() for d in bars.index]
        shown = {n: a.reindex(bars.index) for n, a in averages.items()}
        dates = bars.index
    volumes = bars["Volume"]
    return {
        "symbol": symbol, "range": rng, "currency": market.about(daily).currency, "dates": labels,
        "open": _list(bars["Open"]), "high": _list(bars["High"]), "low": _list(bars["Low"]), "close": _list(bars["Close"]),
        "volume": [int(v) for v in volumes], "avg_vol30": round(float(volumes.tail(30).mean())),
        **{f"ma{n}": _list(shown[n]) for n in AVERAGES},
        "ma_basis": "days", "interval": "hour" if rng == "1W" else "week" if days > 400 else "day",
        "annotations": crosses(closes, averages, dates), "convergence": convergence(closes, averages),
        # The last bar's change by Yahoo's count, for the daily ranges
        "day_pct": round(market.day_change(daily)[1], 2) if rng != "1W" and days <= 400 else None, "note": market.gap_note(daily),
        "stale": got.stale, "as_of": got.fetched_at.isoformat(),
    }
