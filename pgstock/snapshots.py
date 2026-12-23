"""Saves past signals and builds the scoreboard and time machine from them.

The routes fetch the prices and pass them in.
"""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
from sqlalchemy.exc import IntegrityError

from . import market
from . import scoreboard as sb
from .database import upsert
from .models import PricesDaily, SignalSnapshot, db
from .signals import DISCLAIMER, replay_signals

_RET_FIELDS = {1: ("ret_1d", "ret_1d_no"), 5: ("ret_5d", "ret_5d_no"),
               10: ("ret_10d", "ret_10d_no"), 20: ("ret_20d", "ret_20d_no")}


def profile_key(profile_id, preset_key) -> str:
    """Preset if there is one, then profile id, then 'active'"""
    return preset_key or (str(profile_id) if profile_id else "active")


# Price cache
def upsert_prices(symbol: str, df: pd.DataFrame):
    """Saves daily prices. Older rows are rescaled if a split or dividend changed the adjustment."""
    raw = "CloseRaw" in df.columns
    rows = {}
    for idx, r in zip(df.index, df.itertuples(index=False)):
        d = idx.date() if hasattr(idx, "date") else idx
        rows[d] = dict(symbol=symbol, d=d, open_adj=float(r.Open), high_adj=float(r.High), low_adj=float(r.Low),
                       close_adj=float(r.Close), close_raw=float(r.CloseRaw) if raw else None)
    if not rows:
        return
    first = min(rows)
    overlap = PricesDaily.query.filter(PricesDaily.symbol == symbol, PricesDaily.d >= first).order_by(PricesDaily.d).first()
    if overlap and overlap.close_adj and overlap.d in rows:
        ratio = rows[overlap.d]["close_adj"] / overlap.close_adj
        if ratio > 0 and abs(ratio - 1) > 0.0005:
            older = PricesDaily.query.filter(PricesDaily.symbol == symbol, PricesDaily.d < first)
            older.update({c: getattr(PricesDaily, c) * ratio for c in
                          ("open_adj", "high_adj", "low_adj", "close_adj")}, synchronize_session=False)
    upsert(PricesDaily, list(rows.values()), ["symbol", "d"])
    db.session.expire_all()


def prices_list(symbol: str) -> list:
    rows = db.session.query(PricesDaily.d, PricesDaily.close_adj, PricesDaily.open_adj, PricesDaily.close_raw) \
        .filter_by(symbol=symbol).order_by(PricesDaily.d)
    return [{"date": d, "close": close, "open": open_, "close_raw": raw} for d, close, open_, raw in rows]


# Backfill
def backfill_symbol(symbol, df_adj, profile, profile_id, preset_key,
                    lookback_days, source="backfill") -> int:
    """Replays past signals and saves them"""
    upsert_prices(symbol, df_adj)
    since = df_adj.index[-1].date() - timedelta(days=lookback_days)
    records = replay_signals(symbol, df_adj, profile, since=since)
    pkey = profile_key(profile_id, preset_key)
    prices = prices_list(symbol)
    date_to_idx = {p["date"]: i for i, p in enumerate(prices)}
    existing = {s.snapshot_date: s for s in
                SignalSnapshot.query.filter_by(symbol=symbol, profile_key=pkey).all()}
    created = 0
    for rec in records:
        if rec["analysis"] is None:
            continue
        sd = date.fromisoformat(rec["snapshot_date"])
        idx = date_to_idx.get(sd)
        fr = sb.forward_returns(prices, idx) if idx is not None else {}
        mt = sb.matured_through(len(prices), idx) if idx is not None else 0
        snap = existing.get(sd)
        if snap and snap.source == "live":
            _apply_returns(snap, fr)             # don't overwrite live ones, just update the returns
            snap.matured_through = mt
            continue
        fields = dict(
            signal=rec["signal"], confidence=rec["confidence"], signed_score=rec["signed_score"],
            regime=rec["regime"], price_close_adj=rec["price_close_adj"],
            price_close_raw=rec["price_close_raw"], price_next_open_adj=rec["price_next_open_adj"],
            had_ma200=rec["had_ma200"], profile_id=profile_id, preset_key=preset_key,
            profile_key=pkey, source=source, matured_through=mt)
        if snap:
            for k, v in fields.items():
                setattr(snap, k, v)
            _apply_returns(snap, fr)
        else:
            snap = SignalSnapshot(symbol=symbol, snapshot_date=sd, **fields)
            _apply_returns(snap, fr)
            db.session.add(snap)
            created += 1
    _commit_snapshots()
    return created


def _commit_snapshots():
    """Another worker may have saved the same day first. Its copy is as good as ours."""
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()


def _apply_returns(snap, fr: dict):
    for H, (cc_field, no_field) in _RET_FIELDS.items():
        h = fr.get(H)
        if h and h.get("matured"):
            if h.get("cc") is not None:
                setattr(snap, cc_field, h["cc"])
            if h.get("no") is not None:
                setattr(snap, no_field, h["no"])


def mature_symbol(symbol: str, prices: list | None = None):
    """Fills in returns for days that have finished since last time"""
    prices = prices_list(symbol) if prices is None else prices
    if not prices:
        return
    date_to_idx = {p["date"]: i for i, p in enumerate(prices)}
    snaps = SignalSnapshot.query.filter(SignalSnapshot.symbol == symbol,
                                        SignalSnapshot.matured_through < 20).all()
    changed = False
    for snap in snaps:
        idx = date_to_idx.get(snap.snapshot_date)
        if idx is None:
            continue
        fr = sb.forward_returns(prices, idx)
        mt = sb.matured_through(len(prices), idx)
        if mt != snap.matured_through:
            _apply_returns(snap, fr)
            snap.matured_through = mt
            changed = True
    if changed:
        db.session.commit()


# Scoreboard
def _ret_field(snap, H, next_open=False):
    cc, no = _RET_FIELDS[H]
    return getattr(snap, no if next_open else cc)


def build_scoreboard(symbols, profile_key_val, horizon=20, benchmark_rets=None,
                     source="all") -> dict:
    """Builds the whole scoreboard for one profile.

    benchmark_rets is {date: {horizon: return}} for SPY, or None.
    """
    per_ticker = []
    by_regime, by_type = {}, {}
    all_hit_abs, all_hit_rel = [], []
    loaded = []

    for sym in symbols:
        prices = prices_list(sym)
        mature_symbol(sym, prices)
        q = SignalSnapshot.query.filter_by(symbol=sym, profile_key=profile_key_val)
        if source == "live":
            q = q.filter_by(source="live")
        snaps = q.order_by(SignalSnapshot.snapshot_date).all()
        if not snaps:
            per_ticker.append({"symbol": sym, "n": 0, "no_data": True})
            continue

        loaded += snaps
        scores, rets_cc, hits_abs, hits_rel, hold_drift, spark = [], [], [], [], [], []
        now_scale = {p["date"]: p["close"] for p in prices}     # snapshots keep pre-split prices
        for s in snaps:
            r_cc = _ret_field(s, horizon)
            spark.append({"date": s.snapshot_date.isoformat(), "price": now_scale.get(s.snapshot_date, s.price_close_adj),
                          "signal": s.signal, "score": s.signed_score})
            if r_cc is None:
                continue
            scores.append(s.signed_score)
            rets_cc.append(r_cc)
            bench = (benchmark_rets or {}).get(s.snapshot_date, {}).get(horizon)
            ha = sb.hit_absolute(s.signal, r_cc)
            hr = sb.hit_relative(s.signal, r_cc, bench)
            if ha is not None:
                hits_abs.append(ha)
                all_hit_abs.append(ha)
            if hr is not None:
                hits_rel.append(hr)
                all_hit_rel.append(hr)
            if s.signal == "HOLD":
                hold_drift.append(r_cc)
            # Breakdowns
            by_regime.setdefault(s.regime or "Undetermined", []).append((s.signal, r_cc))
            by_type.setdefault(s.signal, []).append(r_cc)

        ic = sb.rank_ic(scores, rets_cc, horizon)
        fwd = {}
        for H in sb.HORIZONS:
            vals_cc = [_ret_field(s, H) for s in snaps]
            vals_no = [_ret_field(s, H, next_open=True) for s in snaps]
            fwd[H] = {"cc": sb.avg(vals_cc), "no": sb.avg(vals_no),
                      "n": len([v for v in vals_cc if v is not None])}
        per_ticker.append({
            "symbol": sym, "n": len(rets_cc), "low_sample": len(rets_cc) < sb.LOW_SAMPLE,
            "latest": {"signal": snaps[-1].signal, "confidence": snaps[-1].confidence,
                       "regime": snaps[-1].regime, "date": snaps[-1].snapshot_date.isoformat(),
                       "source": snaps[-1].source},
            "rank_ic": ic, "hit_abs": sb.hit_rate(hits_abs, horizon), "hit_rel": sb.hit_rate(hits_rel, horizon),
            "fwd": fwd, "hold_drift": sb.avg(hold_drift), "sparkline": spark,
        })

    xs_ic = {H: sb.cross_sectional_ic(_by_date(loaded, H), H) for H in sb.HORIZONS}

    regime_tbl = {reg: {"hit": sb.hit_rate([sb.hit_absolute(sig, r) for sig, r in rows], horizon, len(symbols)),
                        "avg_ret": sb.avg([r for _, r in rows])}
                  for reg, rows in by_regime.items()}
    type_tbl = {t: {"avg_ret": sb.avg(rows), "n": len(rows)} for t, rows in by_type.items()}

    ranked = [p for p in per_ticker if p.get("rank_ic", {}).get("ic") is not None]
    ranked.sort(key=lambda p: p["rank_ic"]["ic"], reverse=True)

    return {
        "horizon": horizon,
        "cross_sectional_ic": xs_ic,
        "per_ticker": per_ticker,
        "by_regime": regime_tbl,
        "by_type": type_tbl,
        "overall_hit_abs": sb.hit_rate(all_hit_abs, horizon, len(symbols)),
        "overall_hit_rel": sb.hit_rate(all_hit_rel, horizon, len(symbols)),
        "best": [{"symbol": p["symbol"], "ic": p["rank_ic"]["ic"]} for p in ranked[:3]],
        "worst": [{"symbol": p["symbol"], "ic": p["rank_ic"]["ic"]} for p in ranked[-3:]][::-1],
        "disclaimer": DISCLAIMER,
    }


# Time Machine
_AVAIL_CHECKS = [
    ("MA200 trend / Golden-Death cross", 200),
    ("12-1 momentum", 253),
    ("ADX / regime classification", 28),
    ("MACD", 26),
    ("RSI / Bollinger", 20),
]


def _availability(n_bars: int) -> dict:
    unavailable = [{"signal": name, "reason": f"needs {need} trading days; only {n_bars} existed on this date"}
                   for name, need in _AVAIL_CHECKS if n_bars < need]
    return {"n_bars": n_bars, "had_ma200": n_bars >= 200,
            "full_panel": not unavailable, "unavailable": unavailable}


def df_to_prices(df) -> list:
    raw = "CloseRaw" in df.columns
    out = []
    for idx, row in df.iterrows():
        d = idx.date() if hasattr(idx, "date") else idx
        out.append({"date": d, "close": float(row["Close"]), "open": float(row["Open"]),
                    "close_raw": float(row["CloseRaw"]) if raw else None})
    return out


def _spy_return(spy_prices, sd, H, key_idx=None):
    """SPY return over the same days"""
    if not spy_prices:
        return None
    d2i = {p["date"]: i for i, p in enumerate(spy_prices)}
    i = d2i.get(sd)
    if i is None:                       # last SPY bar before the date
        prior = [p for p in spy_prices if p["date"] <= sd]
        if not prior:
            return None
        i = len(prior) - 1
    j = i + H
    if j >= len(spy_prices) or not spy_prices[i]["close"]:
        return None
    return round(spy_prices[j]["close"] / spy_prices[i]["close"] - 1, 6)


def _verdict(signal, ret_cc, spy_ret):
    if ret_cc is None:
        return "Outcome still pending — not enough trading days have passed yet."
    pct = ret_cc * 100
    dir_word = "rose" if ret_cc > 0 else "fell" if ret_cc < 0 else "was flat"
    base = f"Signal said {signal}. Over the next 20 days price {dir_word} {abs(pct):.1f}%"
    if spy_ret is not None:
        diff = (ret_cc - spy_ret) * 100
        base += f", {'beating' if diff >= 0 else 'lagging'} SPY by {abs(diff):.1f}%"
    correct = (signal == "BUY" and ret_cc > 0) or (signal == "SELL" and ret_cc < 0)
    if signal in ("BUY", "SELL"):
        base += "." if correct else " — the signal missed."
        if correct and not base.endswith("."):
            base += "."
    else:
        base += " (HOLD makes no directional call)."
    return base


def _price_disclosure(rec, splits=()) -> dict:
    """splits is [(date, ratio)]. Yahoo's old prices are already divided by every split since."""
    adj, raw = rec["price_close_adj"], rec["price_close_raw"]
    for day, ratio in splits:
        if raw and rec.get("snapshot_date") and day.isoformat() > rec["snapshot_date"]:
            raw = round(raw * ratio, 4)
    if raw and adj and abs(adj - raw) / raw > 0.02:
        return {"corporate_action": True, "adjusted": adj, "as_traded": raw,
                "note": ("A split or sizable dividend occurred between this date and today, "
                         "so the adjusted price shown differs from what it really traded at.")}
    return {"corporate_action": False, "adjusted": adj, "as_traded": raw}


def _outcome(prices, idx, rec, spy_prices):
    sd = date.fromisoformat(rec["snapshot_date"])
    fr = sb.forward_returns(prices, idx)
    n = len(prices)
    to_today = round(prices[-1]["close"] / prices[idx]["close"] - 1, 6) if prices[idx]["close"] else None
    horizons = {}
    for H in sb.HORIZONS:
        h = fr[H]
        horizons[H] = {"cc": h["cc"], "no": h["no"], "matured": h["matured"],
                       "spy_cc": _spy_return(spy_prices, sd, H) if h["matured"] else None}
    ret20 = fr[20]["cc"]
    spy20 = _spy_return(spy_prices, sd, 20)
    return {
        "horizons": horizons,
        "to_today": {"cc": to_today, "matured": True, "days": n - 1 - idx},
        "verdict": _verdict(rec["signal"], ret20, spy20),
        "borne_out": (None if ret20 is None or rec["signal"] == "HOLD"
                      else ((rec["signal"] == "BUY" and ret20 > 0) or (rec["signal"] == "SELL" and ret20 < 0))),
    }


def build_timemachine(symbol, df_adj, profile, as_of, spy_prices=None) -> dict:
    """The signal on a past date and what happened after"""
    recs = replay_signals(symbol, df_adj, profile, as_of=as_of)
    if not recs:
        return {"symbol": symbol, "as_of": str(as_of), "analysis": None, "outcome": None,
                "availability": {"any": False, "reason": "No price history on or before this date.",
                                 "unavailable": [], "full_panel": False, "n_bars": 0},
                "price_disclosure": None, "context": [], "disclaimer": DISCLAIMER}
    rec = recs[0]
    prices = df_to_prices(df_adj)      # the same prices the signal came from, however old the date is
    d2i = {p["date"]: i for i, p in enumerate(prices)}
    sd = date.fromisoformat(rec["snapshot_date"])
    idx = d2i.get(sd)
    outcome = _outcome(prices, idx, rec, spy_prices) if idx is not None else None
    return {
        "symbol": symbol, "as_of": rec["snapshot_date"],
        "analysis": rec["analysis"],
        "signed_score": rec["signed_score"],
        "availability": _availability(rec["n_bars"]),
        "outcome": outcome,
        "price_disclosure": _price_disclosure(rec, market.about(df_adj).splits),
        "context": _context_dates(symbol, df_adj, profile, prices, d2i, idx, spy_prices),
        "disclaimer": DISCLAIMER,
    }


def _context_dates(symbol, df_adj, profile, prices, d2i, target_idx, spy_prices):
    """A few other dates to show too, so one good pick doesn't look like proof"""
    n = len(prices)
    if n < 60 or target_idx is None:
        return []
    picks = sorted({int(n * f) for f in (0.25, 0.5, 0.75)})
    out = []
    for pi in picks:
        if abs(pi - target_idx) < 10 or pi >= n - 1:
            continue
        d = prices[pi]["date"]
        recs = replay_signals(symbol, df_adj, profile, as_of=d)
        if not recs or recs[0]["analysis"] is None:
            continue
        r = recs[0]
        fr = sb.forward_returns(prices, pi)
        out.append({"as_of": r["snapshot_date"], "signal": r["signal"],
                    "confidence": r["confidence"], "ret_20d": fr[20]["cc"],
                    "spy_20d": _spy_return(spy_prices, d, 20)})
        if len(out) >= 3:
            break
    return out


def _by_date(snaps, H):
    """{date: [(score, return)]} for all the tickers"""
    out = {}
    for s in snaps:
        r = _ret_field(s, H)
        if r is not None and s.signed_score is not None:
            out.setdefault(s.snapshot_date, []).append((s.signed_score, r))
    return out
