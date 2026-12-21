"""Signal engine. Rule-based, no ML.

Each indicator gives a score from -1 to 1 and a reason. The weighted average
becomes a 0-100 confidence. Not financial advice.
"""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

import indicators as ind

DISCLAIMER = (
    "Algorithmic output, not financial advice. Do your own research before trading."
)


# Old helpers, options_signals.py and /api/quote still use these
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


def _last(series: pd.Series, default=None):
    """Last value that isn't NaN, or default"""
    if series is None or len(series) == 0:
        return default
    s = series.dropna()
    return float(s.iloc[-1]) if len(s) else default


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
    out = {
        "label": "Undetermined", "adx": None, "plus_di": None, "minus_di": None,
        "atr_pct": None, "atr_pct_median": None, "atr": None, "trending": False,
        "volatile": False, "direction": None,
        "family_mult": REGIME_FAMILY_MULT["Undetermined"],
        "haircut": 1.0, "stop_atr_mult": 1.5,
    }
    if hist is None or len(hist) < 30 or not {"High", "Low", "Close"}.issubset(hist.columns):
        return out

    high = hist["High"].astype(float)
    low = hist["Low"].astype(float)
    close = hist["Close"].astype(float)

    adx_d = ind.adx(high, low, close, 14)
    adx_val = _last(adx_d["adx"])
    plus_di = _last(adx_d["plus_di"])
    minus_di = _last(adx_d["minus_di"])

    atr_series = ind.atr(high, low, close, 14)        # used again later
    atr_val = _last(atr_series)
    atr_pct_series = atr_series / close * 100
    atr_pct_val = _last(atr_pct_series)
    atr_pct_median = float(atr_pct_series.tail(50).median()) if atr_pct_series.notna().any() else None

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
RISK_PCT = {"Conservative": 0.5, "Moderate": 1.0, "Aggressive": 2.0}


def analyze_ticker(symbol: str, hist: pd.DataFrame, profile: dict) -> dict | None:
    """Scores one ticker and returns the signal dict, or None if there isn't enough data"""
    if hist is None or len(hist) < 20:
        return None
    if not {"High", "Low", "Close", "Volume"}.issubset(hist.columns):
        return None

    closes = hist["Close"].astype(float)
    highs = hist["High"].astype(float)
    lows = hist["Low"].astype(float)
    volumes = hist["Volume"].astype(float)

    price = float(closes.iloc[-1])
    prev_price = float(closes.iloc[-2]) if len(closes) > 1 else price
    price_up = price >= prev_price

    rvol = compute_rvol(volumes)
    rvol_label = rvol_tier(rvol)
    low_volume = rvol < 0.75

    regime = detect_regime(hist)
    fam_mult = regime["family_mult"]

    # Indicators
    rsi = _last(ind.wilder_rsi(closes, 14), 50.0)
    macd_d = ind.macd(closes)
    macd_hist = _last(macd_d["hist"], 0.0)
    macd_line = _last(macd_d["macd"], 0.0)
    # already computed in detect_regime
    atr_val = regime["atr"] if regime["atr"] is not None else _last(ind.atr(highs, lows, closes, 14), 0.0)
    bb = ind.bollinger(closes, 20, 2)
    pct_b = _last(bb["pct_b"], 0.5)
    obv_sl = ind.obv_slope(closes, volumes, 20)
    mom12 = ind.momentum_12_1(closes)
    mom_n = ind.momentum_simple(closes, int(profile.get("momentum_days", 10)))

    ma20 = float(closes.tail(20).mean()) if len(closes) >= 20 else None
    ma50 = float(closes.tail(50).mean()) if len(closes) >= 50 else None
    ma200 = float(closes.tail(200).mean()) if len(closes) >= 200 else None

    # Signals by family
    members: list[dict] = []   # each has name, family, score, reason, extras

    # Trend
    if ma50 is not None:
        golden = death = False
        if ma200 is not None:
            is_bull = ma50 > ma200
            ma50_s = ind.sma(closes, 50)
            ma200_s = ind.sma(closes, 200)
            golden_s = (ma50_s.shift(1) < ma200_s.shift(1)) & (ma50_s >= ma200_s)
            death_s = (ma50_s.shift(1) > ma200_s.shift(1)) & (ma50_s <= ma200_s)
            golden = bool(golden_s.iloc[-20:].any())
            death = bool(death_s.iloc[-20:].any())
            score = 1.0 if is_bull else -1.0
            if golden:
                tag = "☀ Golden Cross (last 20d)"
            elif death:
                tag = "☽ Death Cross (last 20d)"
            else:
                tag = "MA50 > MA200" if is_bull else "MA50 < MA200"
            reason = f"MA50 ${ma50:.2f} {'>' if is_bull else '<'} MA200 ${ma200:.2f} — {tag}"
        else:
            is_bull = ma20 > ma50
            score = 0.7 if is_bull else -0.7
            reason = (f"MA20 ${ma20:.2f} {'>' if is_bull else '<'} MA50 ${ma50:.2f} — "
                      f"{'bullish' if is_bull else 'bearish'} short-term structure")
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
    obv_score = _clip(obv_sl * 4.0)
    members.append({"name": "OBV Flow", "family": "volume_flow", "score": obv_score,
                    "reason": (f"On-balance volume slope {obv_sl:+.3f} — "
                               f"{'accumulation' if obv_score > 0 else 'distribution' if obv_score < 0 else 'flat'}")})

    if len(volumes) >= 20:
        avg_vol = float(volumes.tail(20).mean())
        vol_ratio = float(volumes.iloc[-1]) / avg_vol if avg_vol > 0 else 1.0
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
        rsi_reason = f"RSI {rsi:.0f} — {note} (pullback timer)"
    else:
        # Extremes tend to come back to the average
        if rsi <= os_:
            rsi_score = 1.0
        elif rsi >= ob:
            rsi_score = -1.0
        else:
            mid = (ob + os_) / 2
            rsi_score = _clip((mid - rsi) / (mid - os_))
        rsi_reason = f"RSI {rsi:.0f} — mean-reversion ({os_:.0f}/{ob:.0f} bands)"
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

    signal = proposed

    # Stop and position size
    stop = None
    sizing = None
    if atr_val > 0:
        k = regime["stop_atr_mult"]
        long_side = weighted >= 0
        stop_dist = k * atr_val
        stop_price = price - stop_dist if long_side else price + stop_dist
        stop_pct = stop_dist / price * 100 if price else 0.0
        stop = {
            "price": round(stop_price, 2),
            "distance": round(stop_dist, 2),
            "pct": round(stop_pct, 2),
            "atr": round(atr_val, 2),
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
# Enough bars for MA200 and 12-1 momentum (253). The backtester uses
# the same window so the results match.
_REPLAY_LOOKBACK = 256


def _bar_date(idx_val):
    return idx_val.date() if hasattr(idx_val, "date") else idx_val


def replay_signals(symbol: str, history: pd.DataFrame, profile: dict,
                   as_of=None, since=None) -> list:
    """Runs the signal engine on past days using only the bars up to each day.

    The backtester, scoreboard and time machine all use this, so there's one
    place to check for lookahead. test_scoreboard.py tests it.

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

    records = []
    single = as_of is not None
    for i in indices:
        sub = hist.iloc[max(0, i - _REPLAY_LOOKBACK + 1): i + 1]
        res = analyze_ticker(symbol, sub, profile)   # only bars up to day i
        if res is None and not single:
            continue
        records.append({
            "snapshot_date": str(_bar_date(dates[i])),
            "bar_index": i,
            "n_bars": len(sub),
            "had_ma200": len(sub) >= 200,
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
    """Finds the biggest one-day moves, measured close minus open.

    detect_type is 'surge' for gains or 'crash' for losses.
    Returns (dates, changes) with the biggest move first.
    """
    if hist is None or hist.empty:
        return [], []

    required = {"Open", "Close"}
    if not required.issubset(hist.columns):
        return [], []

    df = hist[["Open", "Close"]].copy()
    df["change"] = df["Close"].astype(float) - df["Open"].astype(float)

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


DEFAULT_PROFILE = {
    "risk_tolerance": "Moderate",
    "horizon": "Swing",
    "ma_weight": 0.25,
    "volume_weight": 0.25,
    "rsi_weight": 0.25,
    "momentum_weight": 0.25,
    "volume_spike_threshold": 1.5,
    "rsi_overbought": 70.0,
    "rsi_oversold": 30.0,
    "momentum_days": 10,
    "max_trades_per_day": 3,
}


# Research presets
# Based on styles of research, not endorsed by any firm.
# ma_weight is trend, volume_weight is flow, rsi_weight is oscillator.
PRESETS = {
    "momentum_12_1": {
        "key": "momentum_12_1",
        "name": "Cross-sectional momentum (12-1)",
        "research": "Jegadeesh–Titman academic momentum convention",
        "believes": ("Stocks that led the market over the past year (excluding the "
                     "most recent month) tend to keep leading. Trades slowly and "
                     "avoids short-term reversal."),
        "risk_tolerance": "Aggressive", "horizon": "Long-term",
        "ma_weight": 0.30, "momentum_weight": 0.50,
        "volume_weight": 0.10, "rsi_weight": 0.10,
        "volume_spike_threshold": 1.5, "rsi_overbought": 75, "rsi_oversold": 25,
        "momentum_days": 126, "max_trades_per_day": 1,
    },
    "mean_reversion_rsi2": {
        "key": "mean_reversion_rsi2",
        "name": "Short-term mean reversion",
        "research": "Connors-style RSI(2) research family",
        "believes": ("Sharp short-term selloffs inside a longer uptrend tend to "
                     "snap back. Only buys dips above the 200-day average."),
        "risk_tolerance": "Aggressive", "horizon": "Short-term",
        "ma_weight": 0.15, "momentum_weight": 0.10,
        "volume_weight": 0.15, "rsi_weight": 0.60,
        "volume_spike_threshold": 1.5, "rsi_overbought": 90, "rsi_oversold": 10,
        "momentum_days": 4, "max_trades_per_day": 3,
    },
    "trend_following": {
        "key": "trend_following",
        "name": "Trend following",
        "research": "CTA / managed-futures style",
        "believes": ("Ride established trends. MA structure and ADX dominate, "
                     "momentum confirms, volume is largely ignored, stops are wide."),
        "risk_tolerance": "Aggressive", "horizon": "Long-term",
        "ma_weight": 0.55, "momentum_weight": 0.30,
        "volume_weight": 0.05, "rsi_weight": 0.10,
        "volume_spike_threshold": 2.0, "rsi_overbought": 80, "rsi_oversold": 20,
        "momentum_days": 90, "max_trades_per_day": 2,
    },
    "quality_value": {
        "key": "quality_value",
        "name": "Quality + value tilt",
        "research": "Fama-French / quality factor family",
        "believes": ("Prefer profitable, growing businesses bought at reasonable "
                     "prices. Requires a fundamental screen before any technical buy."),
        "risk_tolerance": "Moderate", "horizon": "Long-term",
        "ma_weight": 0.35, "momentum_weight": 0.25,
        "volume_weight": 0.10, "rsi_weight": 0.30,
        "volume_spike_threshold": 1.5, "rsi_overbought": 70, "rsi_oversold": 30,
        "momentum_days": 60, "max_trades_per_day": 1,
        "requires_fundamentals": True,
    },
    "low_vol_income": {
        "key": "low_vol_income",
        "name": "Low-volatility income",
        "research": "Low-volatility factor family",
        "believes": ("Favor stable, low-volatility names near support; penalize "
                     "high ATR%. Effectively a hold-screen for steady compounders."),
        "risk_tolerance": "Conservative", "horizon": "Long-term",
        "ma_weight": 0.40, "momentum_weight": 0.15,
        "volume_weight": 0.15, "rsi_weight": 0.30,
        "volume_spike_threshold": 1.5, "rsi_overbought": 70, "rsi_oversold": 35,
        "momentum_days": 60, "max_trades_per_day": 1,
    },
}


def preset_to_profile(key: str, name: str | None = None) -> dict | None:
    """Turns a preset into a profile dict"""
    p = PRESETS.get(key)
    if not p:
        return None
    return {
        "name": name or p["name"],
        "risk_tolerance": p["risk_tolerance"],
        "horizon": p["horizon"],
        "ma_weight": p["ma_weight"],
        "volume_weight": p["volume_weight"],
        "rsi_weight": p["rsi_weight"],
        "momentum_weight": p["momentum_weight"],
        "volume_spike_threshold": p["volume_spike_threshold"],
        "rsi_overbought": p["rsi_overbought"],
        "rsi_oversold": p["rsi_oversold"],
        "momentum_days": p["momentum_days"],
        "max_trades_per_day": p["max_trades_per_day"],
        "preset_key": key,
    }
