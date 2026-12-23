"""Quotes for the dashboard, portfolio and alerts"""
import json
from datetime import date, datetime, timedelta, timezone

from . import indicators as ind
from . import market
from .database import refresh_interval, upsert
from .models import QuoteCache, db, utcnow
from .signals import compute_rvol, rvol_tier

STALE_LIMIT = timedelta(days=7)      # older than this isn't worth showing
HALTED_DAYS = 10                     # no trades for this long means it was halted or delisted


def fmt_vol(vol):
    if vol is None:
        return "N/A"
    for size, unit in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "K")):
        if vol >= size:
            return f"{vol / size:.1f}{unit}"
    return str(int(vol))


def quote_from_bars(symbol: str, bars, fetched_at=None) -> dict:
    """Builds the quote for one ticker from its daily bars"""
    closes, volumes = bars["Close"], bars["Volume"]
    current = float(closes.iloc[-1])
    raw = bars["CloseRaw"] if "CloseRaw" in bars.columns else closes
    prev = float(raw.iloc[-2]) if len(raw) > 1 else current
    change = float(raw.iloc[-1]) - prev
    ma20 = float(closes.tail(20).mean()) if len(closes) >= 20 else None
    ma50 = float(closes.tail(50).mean()) if len(closes) >= 50 else None
    rsi = ind.last_value(ind.wilder_rsi(closes, 14))
    vol = float(volumes.iloc[-1])
    avg_vol20 = float(volumes.tail(20).mean()) if len(volumes) >= 20 else vol
    rvol = round(compute_rvol(volumes), 2)
    mom = ind.momentum_simple(closes, 10)
    year = bars.tail(252)
    return {
        "symbol": symbol, "price": ind.round_price(current), "change": ind.round_price(change),
        "pct_change": round(change / prev * 100, 2) if prev else 0.0,
        "volume": fmt_vol(int(vol)), "volume_raw": int(vol),
        "vol_ratio": round(vol / avg_vol20, 2) if avg_vol20 > 0 else 1.0,
        "rvol": rvol, "rvol_tier": rvol_tier(rvol),
        "ma20": ind.round_price(ma20) if ma20 else None, "ma50": ind.round_price(ma50) if ma50 else None,
        "above_ma20": current > ma20 if ma20 else None,
        "above_ma50": current > ma50 if ma50 else None,
        "rsi": round(rsi, 1) if rsi is not None else None,
        "momentum_pct": round(mom, 2) if mom is not None else None,
        "high_52w": ind.round_price(float(year["High"].max())), "low_52w": ind.round_price(float(year["Low"].min())),
        "last_trade": bars.index[-1].date().isoformat(),
        "timestamp": (fetched_at or datetime.now(timezone.utc)).isoformat(),
    }


def save_quotes(quotes: dict, times: dict | None = None):
    """times is {symbol: when it was fetched}, now by default"""
    upsert(QuoteCache, [{"symbol": s, "payload": json.dumps(q), "fetched_at": (times or {}).get(s) or utcnow()}
                        for s, q in quotes.items()], ["symbol"])


def _saved(symbols) -> dict:
    """{symbol: (quote, age in seconds)} from the database"""
    out = {}
    rows = db.session.execute(db.select(QuoteCache.symbol, QuoteCache.payload, QuoteCache.fetched_at)
                              .where(QuoteCache.symbol.in_(symbols))).all()
    for sym, payload, at in rows:
        try:
            quote = json.loads(payload)
            if quote.get("price") is not None and at:
                out[sym] = (quote, (utcnow() - at).total_seconds())
        except (TypeError, ValueError, AttributeError):
            continue
    return out


def get_quotes(symbols: list, max_age: float | None = None) -> dict:
    """Quotes from the database if they're fresh enough, otherwise from Yahoo.

    If Yahoo doesn't answer, the last saved quote comes back with stale=True and its age.
    """
    max_age = refresh_interval() if max_age is None else max_age
    saved = _saved(symbols)
    out = {s: {**q, "age_s": round(age)} for s, (q, age) in saved.items() if age < max_age}
    want = [s for s in symbols if s not in out]
    fresh, times = {}, {}
    for s, r in market.daily_many(want, max_age=max_age).items():
        if not r.stale:
            fresh[s] = quote_from_bars(s, r.value, r.fetched_at)
            times[s] = r.fetched_at.replace(tzinfo=None)
            out[s] = {**fresh[s], "age_s": round(r.age)}
    if fresh:
        save_quotes(fresh, times)
    state = market.provider.snapshot()
    for s in want:
        if s in out:
            continue
        if s in saved and saved[s][1] <= STALE_LIMIT.total_seconds():
            quote, age = saved[s]
            out[s] = {**quote, "stale": True, "age_s": round(age)}
        elif state["provider"] == "ok":
            out[s] = {"error": "No data", "code": "not_found", "symbol": s, "stale": False}
        else:
            out[s] = {"error": "No data. " + market.provider.trouble(), "symbol": s, "stale": False,
                      "code": "rate_limited" if state["provider"] == "rate_limited" else "provider_down"}
    # Yahoo can answer today with a price from months ago, if the stock stopped trading
    for q in out.values():
        if q.get("last_trade") and (market.today_et() - date.fromisoformat(q["last_trade"])).days > HALTED_DAYS:
            q["stale"] = True
    return out


def fresh_prices(symbols: list, max_age: float = 300) -> dict:
    """{symbol: price}, leaving out any ticker without a recent price"""
    return {s: float(q["price"]) for s, q in get_quotes(symbols, max_age).items()
            if q.get("price") is not None and not q.get("stale")}
