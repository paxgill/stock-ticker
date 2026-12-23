"""Signal engine. Rule-based, no ML.

Each indicator gives a score from -1 to 1 and a reason. The weighted average
becomes a 0-100 confidence. Not financial advice.
"""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from . import indicators as ind

# Extra rules for research presets, looked up by the profile's preset_key
PRESET_RULES = {
    "mean_reversion_rsi2": {"rsi_period": 2, "buy_above_ma200": True},
}

DISCLAIMER = (
    "Algorithmic output, not financial advice. Do your own research before trading."
)


# The options scan uses this one
def compute_rsi(closes: pd.Series, period: int = 14) -> float:
    """RSI with a simple moving average. The signal engine uses wilder_rsi instead."""
    delta = closes.diff()
    gain = delta.clip(lower=0)
    loss = (-delta).clip(lower=0)
    avg_gain = gain.rolling(window=period, min_periods=period).mean()
    avg_loss = loss.rolling(window=period, min_periods=period).mean()
    rs = avg_gain / avg_loss
    rsi = 100 - (100 / (1 + rs))
    val = rsi.iloc[-1]
    return float(val) if not pd.isna(val) else 50.0


def compute_rvol(volumes: pd.Series, period: int = 20) -> float:
    """Latest volume vs the N-day average"""
    if len(volumes) < period:
        return 1.0
    avg = float(volumes.tail(period).mean())
    return float(volumes.iloc[-1]) / avg if avg > 0 else 1.0


def rvol_tier(rvol: float) -> str:
    if rvol < 0.75:
        return "Low"
    if rvol < 1.25:
        return "Normal"
    if rvol < 2.0:
        return "Elevated"
    return "In Play"


def smooth_prices(closes: pd.Series, window_size: int = 5, smooth_type: str = "mean") -> pd.Series:
    """Rolling average that only looks backward"""
    if window_size <= 1:
        return closes.copy()
    if smooth_type == "median":
        return closes.rolling(window=window_size, min_periods=1).median()
    return closes.rolling(window=window_size, min_periods=1).mean()


# Number helpers
def _clip(x: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def _dir(score: float) -> str:
    if score > 0.05:
        return "bull"
    if score < -0.05:
        return "bear"
    return "neutral"


# Regime (trending/ranging and calm/volatile)
REGIME_FAMILY_MULT = {
    # Trend signals fail in ranges and mean reversion fails in trends,
    # so the weights change with the regime
    "Trending / calm":     {"trend": 1.0, "momentum": 1.0, "volume_flow": 1.0, "oscillator": 0.7},
    "Trending / volatile": {"trend": 1.0, "momentum": 1.0, "volume_flow": 1.0, "oscillator": 0.7},
    "Ranging / calm":      {"trend": 0.5, "momentum": 0.7, "volume_flow": 1.0, "oscillator": 1.3},
    "Ranging / volatile":  {"trend": 0.5, "momentum": 0.7, "volume_flow": 1.0, "oscillator": 1.1},
    "Undetermined":        {"trend": 1.0, "momentum": 1.0, "volume_flow": 1.0, "oscillator": 1.0},
}
REGIME_HAIRCUT = {"Trending / volatile": 0.85, "Ranging / volatile": 0.70}
REGIME_STOP_MULT = {  # ATR multiple for the stop
    "Trending / calm": 1.5, "Trending / volatile": 2.0,
    "Ranging / calm": 1.2, "Ranging / volatile": 1.2, "Undetermined": 1.5,
}


def detect_regime(hist: pd.DataFrame) -> dict:
    """Labels the latest bar as one of four regimes.

    ADX gives trend strength. ATR% vs its 50-day median gives volatility.
    """
    if hist is None or len(hist) < 30 or not {"High", "Low", "Close"}.issubset(hist.columns):
        return _label_regime()
    high, low, close = (hist[c].astype(float) for c in ("High", "Low", "Close"))
    m = _regime_numbers(high.to_frame(), low.to_frame(high.name), close.to_frame(high.name))
    return _label_regime(**{k: _number(v[0]) for k, v in m.items()})


def _number(x):
    """A plain float, or None for NaN"""
    return None if x != x else float(x)


def _last(table: pd.DataFrame) -> np.ndarray:
    """Last value in each column that isn't NaN"""
    end = table.iloc[-1]
    return (table.ffill().iloc[-1] if end.isna().any() else end).to_numpy()


def _regime_numbers(high, low, close) -> dict:
    """Tables with one column per period, and an array with one number per column back"""
    adx = ind.adx(high, low, close, 14)
    atr = ind.atr(high, low, close, 14)
    atr_pct = atr / close * 100
    return {"adx_val": _last(adx["adx"]), "plus_di": _last(adx["plus_di"]), "minus_di": _last(adx["minus_di"]),
            "atr_val": _last(atr), "atr_pct_val": _last(atr_pct), "atr_pct_median": atr_pct.tail(50).median().to_numpy()}


def _label_regime(adx_val=None, plus_di=None, minus_di=None, atr_val=None, atr_pct_val=None, atr_pct_median=None) -> dict:
    out = {
        "label": "Undetermined", "adx": None, "plus_di": None, "minus_di": None,
        "atr_pct": None, "atr_pct_median": None, "atr": None, "trending": False,
        "volatile": False, "direction": None,
        "family_mult": REGIME_FAMILY_MULT["Undetermined"],
        "haircut": 1.0, "stop_atr_mult": 1.5,
    }
    if adx_val is None or atr_pct_val is None or atr_pct_median is None:
        return out

    trending = adx_val >= 25
    volatile = atr_pct_val > atr_pct_median

    if trending and not volatile:
        label = "Trending / calm"
    elif trending and volatile:
        label = "Trending / volatile"
    elif not trending and not volatile:
        label = "Ranging / calm"
    else:
        label = "Ranging / volatile"

    direction = None
    if trending and plus_di is not None and minus_di is not None:
        direction = "up" if plus_di >= minus_di else "down"

    out.update({
        "label": label, "adx": round(adx_val, 1),
        "plus_di": round(plus_di, 1) if plus_di is not None else None,
        "minus_di": round(minus_di, 1) if minus_di is not None else None,
        "atr_pct": round(atr_pct_val, 2), "atr_pct_median": round(atr_pct_median, 2),
        "atr": round(atr_val, 4) if atr_val is not None else None,
        "trending": trending, "volatile": volatile, "direction": direction,
        "family_mult": REGIME_FAMILY_MULT[label],
        "haircut": REGIME_HAIRCUT.get(label, 1.0),
        "stop_atr_mult": REGIME_STOP_MULT[label],
    })
    return out


# Scoring
LOOKBACK = 256        # enough bars for MA200 and 12-1 momentum, which needs 253
BATCH = 250           # days worked out at once when replaying
RISK_PCT = {"Conservative": 0.5, "Moderate": 1.0, "Aggressive": 2.0}


def analyze_ticker(symbol: str, hist: pd.DataFrame, profile: dict) -> dict | None:
    """Scores one ticker and returns the signal dict, or None if there isn't enough data.

    Only the last LOOKBACK bars count, so the live signal, the backtest and the
    scoreboard all see the same thing however much history was loaded.
    """
    return analyze_many([(symbol, hist)], profile)[0]


COLUMNS = ("High", "Low", "Close", "Volume")


def analyze_many(items: list, profile: dict) -> list:
    """analyze_ticker for a list of (symbol, bars), all at once. Much faster than one by one."""
    out = [None] * len(items)
    usable = [i for i, (_, h) in enumerate(items) if h is not None and len(h) >= 20 and set(COLUMNS).issubset(h.columns)]
    if usable:
        windows = {c: np.concatenate([_windows(items[i][1][c].to_numpy(float), [len(items[i][1]) - 1]) for i in usable])
                   for c in COLUMNS}
        for i, m in zip(usable, _measure(windows, profile)):
            out[i] = _judge(items[i][0], m, profile)
    return out


def _windows(values: np.ndarray, ends) -> np.ndarray:
    """The LOOKBACK bars up to and including each end, one row each. NaN before the first bar."""
    tail = values[max(0, ends[0] - LOOKBACK + 1):]
    padded = np.concatenate([np.full(max(0, LOOKBACK - 1 - ends[0]), np.nan), tail])
    return np.lib.stride_tricks.sliding_window_view(padded, LOOKBACK)[np.asarray(ends) - ends[0]]


def _measure(windows: dict, profile: dict) -> list:
    """Every number the rules below look at, as one dict per window"""
    c, v = windows["Close"], windows["Volume"]
    high, low, close = (pd.DataFrame(windows[k].T) for k in ("High", "Low", "Close"))
    n = LOOKBACK - np.isnan(c).sum(axis=1)
    days = int(profile.get("momentum_days", 10))
    rsi_period = PRESET_RULES.get(profile.get("preset_key"), {}).get("rsi_period", 14)
    macd = ind.macd(close)
    ma50, ma200 = ind.sma(close, 50), ind.sma(close, 200)
    change = lambda end, start: np.where(c[:, start] == 0, np.nan, (c[:, end] / c[:, start] - 1) * 100)
    was50, was200 = ma50.shift(1), ma200.shift(1)
    with np.errstate(divide="ignore", invalid="ignore"):
        found = {
            "n": n, "price": c[:, -1], "prev_price": c[:, -2],
            **_regime_numbers(high, low, close),
            "rsi": _last(ind.wilder_rsi(close, rsi_period)),
            "macd_hist": _last(macd["hist"]), "macd_line": _last(macd["macd"]),
            "pct_b": _last(ind.bollinger(close, 20, 2)["pct_b"]),
            "avg_vol": v[:, -20:].mean(axis=1), "last_vol": v[:, -1],
            "ma20": c[:, -20:].mean(axis=1), "ma50": c[:, -50:].mean(axis=1), "ma200": c[:, -200:].mean(axis=1),
            "golden": ((was50 < was200) & (ma50 >= ma200)).tail(20).any().to_numpy(),
            "death": ((was50 > was200) & (ma50 <= ma200)).tail(20).any().to_numpy(),
            "mom12": change(-22, -253), "mom_n": change(-1, -days - 1) if days < LOOKBACK else np.full(len(c), np.nan),
            "obv_slope": ind.obv_slopes(c, v, 20),
        }
    names, columns = list(found), [a.tolist() for a in found.values()]
    return [{k: None if x != x else x for k, x in zip(names, row)} for row in zip(*columns)]


def _judge(symbol: str, m: dict, profile: dict) -> dict | None:
    """Turns the numbers from _measure into a signal"""
    rules = PRESET_RULES.get(profile.get("preset_key"), {})
    n_bars, price = m["n"], m["price"]
    price_up = price >= m["prev_price"]

    rvol = m["last_vol"] / m["avg_vol"] if m["avg_vol"] and m["avg_vol"] > 0 else 1.0
    rvol_label = rvol_tier(rvol)
    low_volume = rvol < 0.75

    regime = _label_regime(**{k: m[k] for k in ("adx_val", "plus_di", "minus_di", "atr_val", "atr_pct_val",
                                                "atr_pct_median")}) if n_bars >= 30 else _label_regime()
    fam_mult = regime["family_mult"]

    # Indicators
    rsi_period = rules.get("rsi_period", 14)
    or_else = lambda k, default: default if m[k] is None else m[k]
    rsi = or_else("rsi", 50.0)
    macd_hist, macd_line = or_else("macd_hist", 0.0), or_else("macd_line", 0.0)
    atr_val = regime["atr"] if regime["atr"] is not None else or_else("atr_val", 0.0)
    pct_b, obv_sl = or_else("pct_b", 0.5), m["obv_slope"]
    mom12, mom_n = m["mom12"], m["mom_n"]
    ma20, ma50, ma200 = m["ma20"], m["ma50"], m["ma200"]

    # Signals by family
    members: list[dict] = []   # each has name, family, score, reason, extras

    # Trend
    if ma50 is not None:
        golden = death = False
        if ma200 is not None:
            is_bull = ma50 > ma200
            golden, death = m["golden"], m["death"]
            score = 1.0 if is_bull else -1.0
            if golden:
                tag = ", golden cross in the last 20 days"
            elif death:
                tag = ", death cross in the last 20 days"
            else:
                tag = ""
            reason = f"50-day average ${ma50:,.2f} is {'above' if is_bull else 'below'} the 200-day ${ma200:,.2f}{tag}"
        else:
            is_bull = ma20 > ma50
            score = 0.7 if is_bull else -0.7
            reason = (f"20-day average ${ma20:,.2f} is {'above' if is_bull else 'below'} the 50-day ${ma50:,.2f} "
                      "(too little history for the 200-day)")
        members.append({"name": "MA Structure", "family": "trend", "score": score,
                        "reason": reason, "golden_cross": golden, "death_cross": death})

    # MACD
    if atr_val > 0:
        macd_score = _clip(macd_hist / (0.5 * atr_val))
    else:
        macd_score = _clip(np.sign(macd_hist))
    members.append({
        "name": "MACD", "family": "trend", "score": macd_score,
        "reason": (f"MACD line {macd_line:+.2f}, histogram {macd_hist:+.2f} — "
                   f"{'bullish' if macd_score > 0 else 'bearish' if macd_score < 0 else 'flat'} momentum"),
    })

    # ADX direction
    if regime["adx"] is not None:
        adx_v = regime["adx"]
        if adx_v >= 20 and regime["plus_di"] is not None:
            di_dir = 1.0 if regime["plus_di"] >= regime["minus_di"] else -1.0
            adx_score = di_dir * min(1.0, adx_v / 50.0)
            reason = (f"ADX {adx_v:.0f} ({'strong' if adx_v >= 25 else 'building'} trend), "
                      f"+DI {regime['plus_di']:.0f} vs -DI {regime['minus_di']:.0f}")
        else:
            adx_score = 0.0
            reason = f"ADX {adx_v:.0f} — no decisive trend (range conditions)"
        members.append({"name": "ADX / DI", "family": "trend", "score": adx_score, "reason": reason})

    # Momentum
    if mom12 is not None:
        m12s = _clip(mom12 / 30.0)
        members.append({"name": "12-1 Momentum", "family": "momentum", "score": m12s,
                        "reason": f"12-1 momentum {mom12:+.1f}% (trailing year, ex-last-month)"})
    if mom_n is not None:
        n = int(profile.get("momentum_days", 10))
        mns = _clip(mom_n / 8.0)
        members.append({"name": "Short Momentum", "family": "momentum", "score": mns,
                        "reason": f"{n}-day return {mom_n:+.1f}%"})

    # Volume
    obv_score = _clip(obv_sl)
    members.append({"name": "OBV Flow", "family": "volume_flow", "score": obv_score,
                    "reason": (f"On-balance volume moving {obv_sl:+.2f}× average volume a day — "
                               f"{'accumulation' if obv_score > 0 else 'distribution' if obv_score < 0 else 'flat'}")})

    if m["avg_vol"] is not None:
        vol_ratio = rvol
        thr = float(profile.get("volume_spike_threshold", 1.5))
        if vol_ratio >= thr:
            vscore = (0.8 if price_up else -0.8) * min(1.0, vol_ratio / (2 * thr) + 0.5)
            reason = f"Volume {vol_ratio:.1f}× 20d avg on {'up' if price_up else 'down'} day — confirmed move"
        else:
            vscore = 0.0
            reason = f"Volume {vol_ratio:.1f}× 20d avg — no spike ({thr}× threshold)"
        if low_volume:
            reason += f" · RVOL {rvol:.2f}× (thin, less reliable)"
        members.append({"name": "Volume Spike", "family": "volume_flow", "score": vscore,
                        "reason": reason, "vol_ratio": round(vol_ratio, 2), "rvol": round(rvol, 2)})

    # Oscillators
    rsi_name = "RSI" if rsi_period == 14 else f"RSI({rsi_period})"
    ob = float(profile.get("rsi_overbought", 70))
    os_ = float(profile.get("rsi_oversold", 30))
    if regime["trending"]:
        # Low RSI in an uptrend is a dip to buy, not a reversal
        trend_up = regime["direction"] != "down"
        if trend_up:
            if rsi < 40:
                rsi_score, note = 0.8, "bullish pullback in uptrend"
            elif rsi > 80:
                rsi_score, note = -0.3, "extended — overbought in uptrend"
            else:
                rsi_score, note = 0.2, "healthy in uptrend"
        else:
            if rsi > 60:
                rsi_score, note = -0.8, "bearish bounce in downtrend"
            elif rsi < 20:
                rsi_score, note = 0.3, "washed out in downtrend"
            else:
                rsi_score, note = -0.2, "weak in downtrend"
        rsi_reason = f"{rsi_name} {rsi:.0f} — {note} (pullback timer)"
    else:
        # Extremes tend to come back to the average
        if rsi <= os_:
            rsi_score = 1.0
        elif rsi >= ob:
            rsi_score = -1.0
        else:
            mid = (ob + os_) / 2
            rsi_score = _clip((mid - rsi) / (mid - os_))
        rsi_reason = f"{rsi_name} {rsi:.0f} — mean-reversion ({os_:.0f}/{ob:.0f} bands)"
    members.append({"name": "RSI", "family": "oscillator", "score": rsi_score,
                    "reason": rsi_reason, "rsi": round(rsi, 1)})

    # Bollinger %B
    bscore = _clip((0.5 - pct_b) * 2.0)
    members.append({"name": "Bollinger %B", "family": "oscillator", "score": bscore,
                    "reason": (f"%B {pct_b:.2f} — near {'lower band (cheap)' if pct_b < 0.5 else 'upper band (rich)'}")})

    # Combine into families
    base_weights = {
        "trend": float(profile.get("ma_weight", 0.25)),
        "momentum": float(profile.get("momentum_weight", 0.25)),
        "volume_flow": float(profile.get("volume_weight", 0.25)),
        "oscillator": float(profile.get("rsi_weight", 0.25)),
    }

    families: dict[str, dict] = {}
    for fam in ("trend", "momentum", "volume_flow", "oscillator"):
        fam_members = [m for m in members if m["family"] == fam]
        if not fam_members:
            continue
        fam_score = sum(m["score"] for m in fam_members) / len(fam_members)
        eff_weight = base_weights[fam] * fam_mult.get(fam, 1.0)
        families[fam] = {
            "score": round(fam_score, 3),
            "base_weight": round(base_weights[fam], 3),
            "regime_mult": fam_mult.get(fam, 1.0),
            "eff_weight": round(eff_weight, 4),
            "contribution": round(eff_weight * fam_score, 4),
            "members": [m["name"] for m in fam_members],
        }

    total_w = sum(f["eff_weight"] for f in families.values())
    if total_w <= 0:
        return None
    weighted = sum(f["eff_weight"] * f["score"] for f in families.values()) / total_w  # -1 to 1

    # Confidence 0-100, lower in rough regimes or on low volume
    confidence = (weighted + 1) / 2 * 100
    haircut = regime["haircut"]
    if haircut != 1.0:
        confidence = 50 + (confidence - 50) * haircut
    if low_volume:
        confidence = confidence + (50 - confidence) * 0.20
    confidence = round(confidence)

    # Thresholds
    risk = profile.get("risk_tolerance", "Moderate")
    thresholds = {
        "Conservative": {"buy": 75, "sell": 28},
        "Moderate":     {"buy": 65, "sell": 35},
        "Aggressive":   {"buy": 55, "sell": 42},
    }
    t = thresholds.get(risk, thresholds["Moderate"])

    proposed = "BUY" if confidence >= t["buy"] else "SELL" if confidence <= t["sell"] else "HOLD"

    # Confirmation rules
    overall_dir = np.sign(weighted)
    agreeing = [f for f, d in families.items()
                if np.sign(d["score"]) == overall_dir and abs(d["score"]) > 0.15]
    confirm_notes = []
    capped = False

    # 1: BUY/SELL needs at least 2 families to agree
    if proposed in ("BUY", "SELL") and len(agreeing) < 2:
        confirm_notes.append(
            f"Only {len(agreeing)} signal family agrees — needs 2 to confirm; capped to HOLD")
        proposed = "HOLD"
        capped = True

    # 2: signals against the trend get capped at HOLD
    regime_gate = False
    if regime["direction"] == "up" and proposed == "SELL":
        confirm_notes.append("SELL opposes an up-trending regime — capped to HOLD")
        proposed, capped, regime_gate = "HOLD", True, True
    elif regime["direction"] == "down" and proposed == "BUY":
        confirm_notes.append("BUY opposes a down-trending regime — capped to HOLD")
        proposed, capped, regime_gate = "HOLD", True, True

    # 3: some presets only buy above the 200-day average
    if rules.get("buy_above_ma200") and proposed == "BUY" and (ma200 is None or price <= ma200):
        confirm_notes.append("This preset only buys above the 200-day average — capped to HOLD")
        proposed, capped = "HOLD", True

    signal = proposed

    # Stop and position size
    stop = None
    sizing = None
    if atr_val > 0:
        k = regime["stop_atr_mult"]
        # A stop on a HOLD is for shares you already own
        long_side = signal != "SELL"
        stop_dist = k * atr_val
        stop_price = price - stop_dist if long_side else price + stop_dist
        stop_pct = stop_dist / price * 100 if price else 0.0
        stop = {
            "price": ind.round_price(stop_price),
            "distance": ind.round_price(stop_dist),
            "pct": round(stop_pct, 2),
            "atr": ind.round_price(atr_val),
            "atr_multiple": k,
            "side": "long" if long_side else "short",
            "basis": f"{k}× ATR ({regime['label']} regime)",
        }
        risk_pct = RISK_PCT.get(risk, 1.0)
        pos_pct = min(100.0, risk_pct / stop_pct * 100) if stop_pct > 0 else None
        sizing = {
            "risk_pct": risk_pct,
            "position_pct": round(pos_pct, 1) if pos_pct else None,
            "note": (f"Illustrative: risking {risk_pct}% of portfolio with a "
                     f"{stop_pct:.1f}% stop ≈ a {pos_pct:.0f}% position." if pos_pct
                     else "Illustrative only."),
        }

    # Signal list for the UI
    all_signals = []
    for m in members:
        sig = {
            "name": m["name"],
            "family": m["family"],
            "direction": _dir(m["score"]),
            "score": round(m["score"], 3),
            "reason": m["reason"],
        }
        for extra in ("golden_cross", "death_cross", "vol_ratio", "rvol", "rsi"):
            if extra in m:
                sig[extra] = m[extra]
        all_signals.append(sig)

    # Summary from the strongest families
    ranked_fams = sorted(families.items(), key=lambda kv: abs(kv[1]["contribution"]), reverse=True)
    fam_label = {"trend": "Trend", "momentum": "Momentum",
                 "volume_flow": "Volume flow", "oscillator": "Oscillator"}
    lead = [fam_label[f] for f, d in ranked_fams if abs(d["score"]) > 0.15]
    reasoning = (" + ".join(lead[:3]) if lead else "Mixed signals")
    if capped:
        reasoning += " (confirmation gate applied)"

    return {
        "symbol":         symbol,
        "signal":         signal,
        "confidence":     confidence,
        "reasoning":      reasoning,
        "signals":        all_signals,
        "price":          price,
        "thresholds":     t,
        "risk_tolerance": risk,
        "rvol":           round(rvol, 2),
        "rvol_tier":      rvol_label,
        "regime":         regime,
        "families":       families,
        "weighted_score": round(weighted, 3),
        "confirmations": {
            "families_agreeing": len(agreeing),
            "required": 2,
            "agreeing_families": [fam_label[f] for f in agreeing],
            "capped_to_hold": capped,
            "regime_gate_applied": regime_gate,
            "notes": confirm_notes,
        },
        "suggested_stop": stop,
        "position_sizing": sizing,
        "disclaimer":     DISCLAIMER,
    }


# Replay past signals


def _bar_date(idx_val):
    return idx_val.date() if hasattr(idx_val, "date") else idx_val


def replay_signals(symbol: str, history: pd.DataFrame, profile: dict,
                   as_of=None, since=None) -> list:
    """Runs the signal engine on past days using only the bars up to each day.

    The backtester, scoreboard and time machine all use this, so there's one
    place to check for lookahead. test_replay.py tests it.

    history needs split-adjusted OHLCV with a DatetimeIndex. CloseRaw is optional
    and only for display.

    Days without enough bars are skipped, unless as_of asks for that exact day.
    """
    if history is None or history.empty:
        return []
    hist = history.dropna(subset=["Close"])
    if hist.empty:
        return []
    n = len(hist)
    dates = list(hist.index)
    has_raw = "CloseRaw" in hist.columns
    closes_adj = hist["Close"].astype(float).tolist()
    closes_raw = hist["CloseRaw"].astype(float).tolist() if has_raw else None
    opens_adj = hist["Open"].astype(float).tolist() if "Open" in hist.columns else None

    if as_of is not None:
        target = date.fromisoformat(str(as_of)[:10]) if not isinstance(as_of, date) else as_of
        idxs = [i for i in range(n) if _bar_date(dates[i]) <= target]
        if not idxs:
            return []                      # before this ticker's history starts
        indices = [idxs[-1]]
    else:
        since_d = None
        if since is not None:
            since_d = date.fromisoformat(str(since)[:10]) if not isinstance(since, date) else since
        indices = [i for i in range(n) if since_d is None or _bar_date(dates[i]) >= since_d]

    results = {}
    enough = [i for i in indices if i >= 19] if set(COLUMNS).issubset(hist.columns) else []
    columns = {c: hist[c].to_numpy(float) for c in COLUMNS} if enough else {}
    for at in range(0, len(enough), BATCH):
        ends = enough[at:at + BATCH]
        windows = {c: _windows(x, ends) for c, x in columns.items()}         # only bars up to day i
        results.update(zip(ends, (_judge(symbol, m, profile) for m in _measure(windows, profile))))

    records = []
    single = as_of is not None
    for i in indices:
        res = results.get(i)
        if res is None and not single:
            continue
        records.append({
            "snapshot_date": str(_bar_date(dates[i])),
            "bar_index": i,
            "n_bars": min(i + 1, LOOKBACK),
            "had_ma200": i >= 199,
            "price_close_adj": round(closes_adj[i], 4),
            "price_close_raw": round(closes_raw[i], 4) if closes_raw else None,
            "price_next_open_adj": round(opens_adj[i + 1], 4) if (opens_adj and i + 1 < n) else None,
            "signal": res["signal"] if res else None,
            "confidence": res["confidence"] if res else None,
            "signed_score": res["weighted_score"] if res else None,
            "regime": (res.get("regime") or {}).get("label") if res else None,
            "analysis": res,
        })
    return records


def detect_surge_crash(
    hist: pd.DataFrame,
    detect_type: str = "surge",
    num_output: int = 5,
) -> tuple[list[str], list[float]]:
    """Finds the biggest one-day moves in percent, from one close to the next.

    detect_type is 'surge' for gains or 'crash' for losses.
    Returns (dates, changes) with the biggest move first.
    """
    if hist is None or hist.empty:
        return [], []

    if "Close" not in hist.columns:
        return [], []

    df = pd.DataFrame({"change": hist["Close"].astype(float).pct_change() * 100})

    detect_type = (detect_type or "surge").lower()
    if detect_type == "crash":
        df = df[df["change"] < 0].sort_values("change", ascending=True)
    else:
        df = df[df["change"] > 0].sort_values("change", ascending=False)

    num_output = max(1, int(num_output))
    df = df.head(num_output)

    def _to_date_str(idx_val) -> str:
        try:
            return idx_val.date().isoformat()
        except AttributeError:
            return str(idx_val)[:10]

    dates = [_to_date_str(i) for i in df.index]
    changes = [round(float(v), 4) for v in df["change"]]
    return dates, changes
