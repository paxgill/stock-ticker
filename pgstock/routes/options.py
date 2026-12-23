import re
from datetime import date

from flask import Blueprint, jsonify, request

from .. import market, validate
from .. import options as engine
from ..models import WatchlistItem
from ..narratives import generate_options_plan
from ..validate import ApiError
from .market import no_data

bp = Blueprint("options", __name__)


def _number(v, default=None):
    """float, or default if it's missing or NaN"""
    try:
        f = float(v)
        return default if f != f else f
    except (TypeError, ValueError):
        return default


def _rows(df) -> list:
    return [{"strike": _number(r.get("strike")), "lastPrice": _number(r.get("lastPrice")),
             "bid": _number(r.get("bid")), "ask": _number(r.get("ask")),
             "volume": max(0, int(_number(r.get("volume"), 0))), "openInterest": max(0, int(_number(r.get("openInterest"), 0))),
             "impliedVolatility": _number(r.get("impliedVolatility")), "inTheMoney": r.get("inTheMoney") is True}
            for r in df.astype(object).to_dict("records")]


def max_pain(calls: list, puts: list):
    """Strike where all the open options together are worth the least"""
    strikes = sorted({r["strike"] for r in calls + puts if r["strike"] is not None})
    if not strikes or not any(r["openInterest"] for r in calls + puts):
        return None
    pain = lambda s: (sum(max(0.0, s - r["strike"]) * r["openInterest"] for r in calls if r["strike"] is not None)
                      + sum(max(0.0, r["strike"] - s) * r["openInterest"] for r in puts if r["strike"] is not None))
    return round(min(strikes, key=pain), 2)


@bp.get("/api/options/expirations/<ticker>")
def expirations(ticker):
    sym = validate.symbol(ticker)
    exps = market.expirations(sym)
    if exps is None:
        raise no_data(sym, options=True)
    return jsonify({"ticker": sym, "expirations": exps})


@bp.get("/api/options/chain/<ticker>/<expiration>")
def chain(ticker, expiration):
    sym = validate.symbol(ticker)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", expiration):
        raise ApiError("Invalid expiration date format (YYYY-MM-DD)")
    got = market.chains_many([(sym, expiration)]).get((sym, expiration))
    if got is None:
        raise no_data(sym, options=True)
    return jsonify({"ticker": sym, "expiration": expiration, "calls": _rows(got.calls), "puts": _rows(got.puts)})


@bp.get("/api/options/summary/<ticker>")
def summary(ticker):
    """Put/call ratio, max pain and open interest for the next 8 expirations"""
    sym = validate.symbol(ticker)
    exps = market.expirations(sym)
    if exps is None:
        raise no_data(sym, options=True)
    if not exps:
        raise ApiError("No options data available", "not_found")
    got = market.chains_many([(sym, e) for e in exps[:8]])
    sides = {e: (_rows(c.calls), _rows(c.puts)) for (_, e), c in got.items()}
    if not sides:
        raise no_data(sym, options=True)
    call_oi = sum(r["openInterest"] for c, _ in sides.values() for r in c)
    put_oi = sum(r["openInterest"] for _, p in sides.values() for r in p)
    near = min(sides)                    # max pain uses the nearest expiration only
    return jsonify({"ticker": sym, "put_call_ratio": round(put_oi / call_oi, 3) if call_oi else None,
                    "max_pain": max_pain(*sides[near]), "max_pain_expiration": near,
                    "total_call_oi": call_oi, "total_put_oi": put_oi, "expirations": exps})


# Signals
def _overrides(args) -> dict:
    """Scoring and trade settings from the query string. Ones that aren't sent keep the strategy's own."""
    out = {}
    for key, label, lo, hi in (("ivr_min", "Lowest IV level", 0, 100), ("ivr_max", "Highest IV level", 0, 100),
                               ("dte_min", "Fewest days", 0, 1500), ("dte_max", "Most days", 0, 1500),
                               ("take_profit", "Take profit", 1, 1000)):
        if args.get(key) not in (None, ""):
            out[key] = validate.number(args[key], label, lo, hi)
    for lo, hi in (("dte_min", "dte_max"), ("ivr_min", "ivr_max")):
        if lo in out and hi in out and out[lo] > out[hi]:
            raise ApiError("The lowest value can't be above the highest one.")
    for key, options in (("rsi_signal", ("oversold", "neutral", "overbought", "any")), ("iv_regime", ("high", "low", "any")),
                         ("trend_requirement", ("bullish", "bearish", "consolidating", "above_200sma", "below_200sma", "any"))):
        if args.get(key):
            out[key] = validate.choice(args[key], options, key)
    return out


def _finish(results, strategy_id):
    """Adds the plain English plan and the earnings warning"""
    trades = [r["ticker"] for r in results if r["suggested_trade"]]
    earnings = market.earnings_many(trades, wait=12) if trades else {}
    for r in results:
        trade, earn = r["suggested_trade"], earnings.get(r["ticker"])
        r["earnings_risk"] = bool(trade and earn and date.fromisoformat(earn) <= date.fromisoformat(trade["expiry"]))
        if r["earnings_risk"]:
            r["earnings_date"] = earn
        plan = generate_options_plan(r, strategy_id)
        if plan:
            r["plain_english_plan"] = plan
    return jsonify(results)


def _strategy(name):
    if name.lower() not in engine.STRATEGY_CONFIGS:
        raise ApiError("There is no strategy with that name.", "not_found")
    return name.lower()


def _tickers(args):
    return validate.symbols([t for t in args.get("tickers", "").split(",") if t.strip()], 50)


@bp.get("/api/options/signals/strategies")
def strategies():
    keys = ("ivr_min", "ivr_max", "rsi_signal", "iv_regime", "trend_requirement", "dte_entry", "profit_target_pct")
    return jsonify([{"id": sid, **{k: cfg.get(k) for k in keys}} for sid, cfg in engine.STRATEGY_CONFIGS.items()])


@bp.get("/api/options/signals/recommend/<strategy_id>")
def recommend(strategy_id):
    """Scores tickers for a strategy. Uses the watchlist if tickers is empty."""
    sid, over = _strategy(strategy_id), _overrides(request.args)
    tickers = _tickers(request.args) or [w.symbol for w in WatchlistItem.query.all()]
    results = engine.recommend_for_strategy(sid, tickers, over)
    if tickers and not results and market.provider.status != "ok":
        raise no_data()
    return _finish(results, sid)


@bp.get("/api/options/signals/scan")
def scan():
    """Scans the watchlist plus any extra tickers and returns the best top_n"""
    sid, over = _strategy(request.args.get("strategy_id", "iron_condor")), _overrides(request.args)
    try:
        top_n = max(1, min(25, int(request.args.get("top_n", 10))))
    except ValueError:
        top_n = 10
    tickers = list(dict.fromkeys([w.symbol for w in WatchlistItem.query.all()] + _tickers(request.args)))
    results = engine.recommend_for_strategy(sid, tickers, over)
    if tickers and not results and market.provider.status != "ok":
        raise no_data()
    return _finish([r for r in results if r["signal"] != "AVOID"][:top_n], sid)
