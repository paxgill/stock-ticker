"""Signals, backtests, the scoreboard and the time machine"""
from datetime import date, timedelta

from flask import Blueprint, Response, jsonify, request

from .. import evidence, market, validate
from .. import scoreboard as sb
from .. import snapshots as snap
from ..backtest import run_backtest
from ..basket import run_basket
from ..history import active_profile, benchmark_prices, closed_bars, refresh_prices, resolve_profile
from ..models import SignalSnapshot, WatchlistItem, db
from ..narratives import generate_trade_description
from ..presets import DEFAULT_PROFILE
from ..signals import DISCLAIMER, analyze_many
from ..validate import ApiError
from .journal import csv_response
from .market import no_data

bp = Blueprint("research", __name__)


def watchlist_signals(items) -> list:
    """The engine's result for each ticker, BUY first, then HOLD, then SELL"""
    profile = active_profile()
    tested = all(profile.get(k) == v for k, v in DEFAULT_PROFILE.items() if k not in ("horizon", "max_trades_per_day")) \
        and not profile.get("preset_key")
    got = market.daily_many([i.symbol for i in items], "2y")
    out = []
    items = [i for i in items if i.symbol in got]
    for item, a in zip(items, analyze_many([(i.symbol, market.full_day(got[i.symbol].value, got[i.symbol].fetched_at))
                                            for i in items], profile)):
        if a:
            r, cur = got[item.symbol], market.about(got[item.symbol].value).currency
            if cur != "USD":
                for s in a["signals"]:
                    s["reason"] = s["reason"].replace("$", "")
            a.update(name=item.name, tier=item.tier, description=generate_trade_description(a), stale=r.stale,
                     currency=cur, past=evidence.after(a["confidence"]) if tested else None, as_of=r.value.index[-1].date().isoformat())
            if market.session_share(r.value, r.fetched_at) < 1 and market.about(r.value).kind != "CRYPTOCURRENCY":
                a["description"] += " The day isn't over, so today's volume is scaled up to a full day."
            out.append(a)
    order = {"BUY": 0, "HOLD": 1, "SELL": 2}
    # Within SELL the lowest score is the strongest, so it goes first
    out.sort(key=lambda a: (order[a["signal"]], a["confidence"] if a["signal"] == "SELL" else -a["confidence"]))
    return out


@bp.get("/api/evidence")
def signal_evidence():
    """How the default settings did in a long test, by score"""
    return jsonify(evidence.table())


@bp.get("/api/suggestions")
def suggestions():
    items = WatchlistItem.query.all()
    out = watchlist_signals(items)
    if items and not out and market.provider.status != "ok":
        raise no_data()
    return jsonify(out)


@bp.get("/api/suggestions/export/csv")
def export_suggestions():
    out = watchlist_signals(WatchlistItem.query.all())
    if not out:
        return Response("No suggestions", mimetype="text/plain")
    name, now = active_profile().get("name", "Default"), market.now_et().strftime("%Y-%m-%d %H:%M ET")
    rows = [{"Symbol": a["symbol"], "Name": a["name"], "Tier": a["tier"], "Signal": a["signal"],
             "Confidence": f"{a['confidence']}%", "Price": round(a["price"], 2), "Reasoning": a["reasoning"],
             "Profile": name, "Generated": now} for a in out]
    return csv_response(rows, list(rows[0]), "suggestions.csv")


# Backtests
MAX_DAYS = 12 * 252           # each day takes a few milliseconds, and the server gives up after 3 minutes


def _range(d):
    start, end = validate.day(d.get("start"), "Start date"), validate.day(d.get("end"), "End date")
    if start and end and start >= end:
        raise ApiError("The start date has to be before the end date.")
    return start, end


@bp.post("/api/backtest")
def backtest():
    """Body: {symbol, profile_id or preset_key, start, end, cost_bps}. Last 3 years by default."""
    d = validate.body()
    sym = validate.symbol(d.get("symbol"))
    if d.get("preset_key"):
        profile = resolve_profile(preset_key=str(d["preset_key"]))[0]
        if not profile:
            raise ApiError(f"Unknown preset '{str(d['preset_key'])[:40]}'")
    elif d.get("profile_id"):
        profile = resolve_profile(validate.number(d["profile_id"], "Profile", hi=validate.MAX_ID, integer=True))[0]
        if not profile:
            raise ApiError("Profile not found.", "not_found")
    else:
        profile = active_profile()
    cost = validate.number(d.get("cost_bps"), "Trading cost", 0, 1000, default=0.0)
    start, end = _range(d)
    # A year more than the test needs, for the 200-day average and 12-month momentum
    early = start or (end and end - timedelta(days=3 * 365))
    age = (market.today_et() - early).days if early else 0
    bars = market.daily(sym, "5y" if age < 4 * 365 - 30 else "10y" if age < 9 * 365 else "max", max_age=3600)
    if bars is None:
        raise no_data(sym)
    if len(bars) < 60:
        raise ApiError(f"Not enough history for {sym}.", "not_found")
    asked, start = start, start or max(bars.index[0].date(), (end or bars.index[-1].date()) - timedelta(days=3 * 365))
    if sum(start <= d <= (end or d) for d in bars.index.date) > MAX_DAYS:
        raise ApiError(f"That's too long to replay day by day. Pick {MAX_DAYS // 252} years or less.")
    result = run_backtest(sym, bars, profile, start=start, end=end, cost_bps=cost)
    if "error" in result:
        raise ApiError(result["error"])
    if asked and asked < bars.index[0].date():
        result["warnings"].insert(0, f"Prices for {sym} start on {bars.index[0]:%Y-%m-%d}, so the test does too.")
    return jsonify({**result, "profile_name": profile.get("name", "Active profile")})


@bp.post("/api/backtest/basket")
def basket():
    d = validate.body()
    syms = validate.symbols(d.get("symbols"), 60) or [w.symbol for w in WatchlistItem.query.all()][:60]
    if len(syms) < 2:
        raise ApiError("A basket needs at least 2 tickers.")
    top_k = validate.number(d.get("top_k"), "Stocks to hold", 1, 50, default=5, integer=True)
    cost = validate.number(d.get("cost_bps"), "Trading cost", 0, 1000, default=0.0)
    vol = d.get("vol_target")
    vol = validate.number(vol, "Volatility target (percent)", 1, 100) if vol not in (None, "", 0) else None
    start, end = _range(d)
    if top_k >= len(syms):
        raise ApiError(f"Pick fewer than {len(syms)} stocks to hold, or add tickers. Otherwise there's nothing to rank.")
    span = "10y" if start and start < market.today_et() - timedelta(days=4 * 365 - 30) else "5y"
    got = {s: r.value for s, r in market.daily_many([*syms, "SPY"], span, max_age=3600).items()}
    if "SPY" not in got:
        raise no_data("SPY")
    bars = {s: got[s] for s in syms if s in got}
    if len(bars) < 2:
        raise no_data()
    out = run_basket(bars, got["SPY"], min(top_k, len(bars)), start, end, cost, vol)
    if "error" in out:
        raise ApiError(out["error"])
    if start and (first := date.fromisoformat(out["dates"][0])) > start + timedelta(days=45):
        out["warnings"].insert(0, f"Prices don't go back far enough for that start date, so the first trade is on {first}.")
    missing = [s for s in syms if s not in got]
    if missing:
        out["warnings"].append(f"No prices for {', '.join(missing)}, so they were left out.")
    return jsonify(out)


# Scoreboard
def _profile_from(args):
    pid = args.get("profile_id")
    key = args.get("preset_key")
    profile, pid, preset = resolve_profile(
        validate.number(pid, "Profile", hi=validate.MAX_ID, integer=True) if pid else None, str(key) if key else None)
    if not profile:
        raise ApiError("Profile not found.", "not_found")
    return profile, pid, preset


@bp.post("/api/scoreboard/backfill")
def backfill():
    d = validate.body()
    days = max(30, min(365, validate.number(d.get("lookback_days"), "Days to look back", default=180, integer=True)))
    profile, pid, preset = _profile_from(d)
    syms = validate.symbols(d.get("symbols")) or [w.symbol for w in WatchlistItem.query.all()]
    if not syms:
        raise ApiError("No symbols to backfill.")
    # Enough for the oldest signal to have a full year of prices before it
    bars = closed_bars(syms, "5y" if days > 330 else "2y", max_age=300)
    results, created = [], 0
    for s in syms:
        if s not in bars or len(bars[s]) < 60:
            results.append({"symbol": s, "snapshots": 0, "error": "no history"})
            continue
        n = snap.backfill_symbol(s, bars[s], profile, pid, preset, days)
        created += n
        results.append({"symbol": s, "snapshots": n})
    if market.provider.status != "ok" and not bars:
        raise no_data()
    return jsonify({"created": created, "symbols": results, "lookback_days": days,
                    "profile_key": snap.profile_key(pid, preset)})


@bp.get("/api/scoreboard")
def scoreboard():
    horizon = validate.number(request.args.get("horizon"), "Horizon", default=20, integer=True)
    if horizon not in sb.HORIZONS:
        horizon = 20
    use_spy = request.args.get("benchmark", "spy") == "spy"
    _, pid, preset = _profile_from(request.args)
    pkey = snap.profile_key(pid, preset)
    syms = sorted(s for (s,) in db.session.query(SignalSnapshot.symbol).filter_by(profile_key=pkey).distinct())
    if not syms:
        return jsonify({"empty": True, "per_ticker": [], "cross_sectional_ic": {}, "disclaimer": DISCLAIMER})
    refresh_prices(syms)

    returns = None
    if use_spy:
        spy = benchmark_prices()
        returns = {p["date"]: {h: (round(spy[i + h]["close"] / p["close"] - 1, 6) if i + h < len(spy) and p["close"] else None)
                               for h in sb.HORIZONS} for i, p in enumerate(spy)}
    data = snap.build_scoreboard(syms, pkey, horizon, returns, request.args.get("source", "all"))
    data.update(empty=False, benchmark="spy" if use_spy else "none", survivorship_note=(
        "These are stocks you picked and kept, so the results look better than they would for a random list."),
        overlap_note=(f"Returns over {horizon} days overlap from one day to the next, so the ranges use the number "
                      "of separate periods, not the number of days."))
    return jsonify(data)


@bp.get("/api/scoreboard/<ticker>")
def scoreboard_symbol(ticker):
    sym = validate.symbol(ticker)
    snap.mature_symbol(sym)
    rows = SignalSnapshot.query.filter_by(symbol=sym).order_by(SignalSnapshot.snapshot_date).all()
    return jsonify({"symbol": sym, "timeline": [r.to_dict() for r in rows], "disclaimer": DISCLAIMER})


# Time machine
def time_machine(ticker, args) -> dict:
    sym = validate.symbol(ticker)
    if not args.get("as_of"):
        raise ApiError("as_of date required (YYYY-MM-DD)")
    as_of = validate.day(args["as_of"], "as_of")
    profile = _profile_from(args)[0]
    age = (market.today_et() - as_of).days
    span = "2y" if age < 330 else "5y" if age < 1400 else "10y" if age < 3200 else "max"
    bars = closed_bars([sym], span).get(sym)
    if bars is None:
        raise no_data(sym)
    spy = closed_bars(["SPY"], span).get("SPY")
    out = snap.build_timemachine(sym, bars, profile, as_of, spy_prices=snap.df_to_prices(spy) if spy is not None else None)
    if len(bars) > 200:                  # needs about 200 bars before the first date
        out["earliest_full_date"] = bars.index[200].date().isoformat()
    return out


@bp.get("/api/timemachine/<ticker>")
def timemachine(ticker):
    return jsonify(time_machine(ticker, request.args))
