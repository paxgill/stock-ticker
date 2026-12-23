"""Quotes for the dashboard, portfolio and alerts"""
import json
from datetime import date, datetime, timedelta, timezone

import pandas as pd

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


def year_range(bars) -> tuple:
    """(low, high) of the past calendar year, as prices traded. Dividends would lower the old ones."""
    year = bars[bars.index > bars.index[-1] - pd.DateOffset(years=1)]
    back = year["CloseRaw"] / year["Close"] if "CloseRaw" in year.columns else 1.0      # undoes the dividend adjustment
    return float((year["Low"] * back).min()), float((year["High"] * back).max())


def quote_from_bars(symbol: str, bars, fetched_at=None) -> dict:
    """Builds the quote for one ticker from its daily bars"""
    closes, volumes = bars["Close"], bars["Volume"]
    pace = market.full_day(bars, fetched_at)["Volume"]            # today's volume as if the day were over
    current = float(closes.iloc[-1])
    change, pct = market.day_change(bars)
    ma20 = float(closes.tail(20).mean()) if len(closes) >= 20 else None
    ma50 = float(closes.tail(50).mean()) if len(closes) >= 50 else None
    rsi = ind.last_value(ind.wilder_rsi(closes, 14))
    vol = float(volumes.iloc[-1])
    rvol = round(compute_rvol(pace), 2)
    mom = ind.momentum_simple(closes, 10)
    low, high = year_range(bars)
    about = market.about(bars)
    return {
        "symbol": symbol, "price": ind.round_price(current), "change": ind.round_price(change),
        "pct_change": round(pct, 2),
        "volume": fmt_vol(int(vol)), "volume_raw": int(vol),
        "vol_ratio": rvol, "rvol": rvol, "rvol_tier": rvol_tier(rvol),
        "ma20": ind.round_price(ma20) if ma20 else None, "ma50": ind.round_price(ma50) if ma50 else None,
        "above_ma20": current > ma20 if ma20 else None,
        "above_ma50": current > ma50 if ma50 else None,
        "rsi": round(rsi, 1) if rsi is not None else None,
        "momentum_pct": round(mom, 2) if mom is not None else None,
        "high_52w": ind.round_price(high),
        "low_52w": ind.round_price(low), "currency": about.currency,
        "last_trade": bars.index[-1].date().isoformat(), "note": market.gap_note(bars),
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


def saved_quotes(symbols: list) -> dict:
    """The last quotes we saved, however old, without asking Yahoo. age_s says how old."""
    return {s: {**q, "age_s": round(age), "stale": age > STALE_LIMIT.total_seconds()}
            for s, (q, age) in _saved(symbols).items()}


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
    # What one unit of the price's currency is worth in dollars, for adding up a portfolio
    rates = market.usd_rates({q.get("currency") for q in out.values()})
    for q in out.values():
        if q.get("currency") in rates:
            q["usd_rate"] = float(rates[q["currency"]].iloc[-1])
    # Saved with the rate. A portfolio opened from saved prices would add up yen as dollars without it.
    for s, q in fresh.items():
        rate = out[s].get("usd_rate") or (saved[s][0].get("usd_rate") if s in saved else None)
        if rate:
            q["usd_rate"] = out[s]["usd_rate"] = rate
    if fresh:
        save_quotes(fresh, times)
    return out


def prices_first(symbols: list) -> dict:
    """Only the price and today's change, for tickers whose full quote is going to take a while.

    One request for 20 tickers, so all prices can show before the histories are in. These are
    never saved, and get_quotes doesn't use them.
    """
    saved, limit = _saved(symbols), refresh_interval()
    slow = [s for s in symbols if not (s in saved and saved[s][1] < limit) and not market.has_bars(s)]
    return {s: {"symbol": s, "price": ind.round_price(r.value["price"]), "change": ind.round_price(r.value["change"]),
                "pct_change": round(r.value["pct_change"], 2), "currency": r.value["currency"],
                "last_trade": r.value["day"].isoformat(), "age_s": round(r.age)}
            for s, r in market.prices_now(slow).items() if (market.today_et() - r.value["day"]).days <= HALTED_DAYS}


def fresh_prices(symbols: list, max_age: float = 300) -> dict:
    """{symbol: price}, leaving out any ticker without a recent price"""
    return {s: float(q["price"]) for s, q in get_quotes(symbols, max_age).items()
            if q.get("price") is not None and not q.get("stale")}
