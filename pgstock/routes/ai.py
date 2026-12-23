"""AI summaries. Without a key they all answer {"enabled": false}."""
from datetime import date
from functools import wraps

from flask import Blueprint, jsonify, request

from .. import ai, market, validate
from ..database import cache_get, cache_set
from ..models import TradeLog, WatchlistItem
from ..narratives import fetch_index_data
from ..validate import ApiError
from .market import stamp
from .research import time_machine, watchlist_signals

bp = Blueprint("ai", __name__)


def needs_key(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        return fn(*args, **kwargs) if ai.ai_enabled() else jsonify({"enabled": False})
    return wrapper


def _forced():
    return request.args.get("force") == "1"


@bp.get("/api/ai/status")
def status():
    return jsonify({"enabled": ai.ai_enabled(), "model": ai.MODEL})


@bp.get("/api/ai/briefing")
@needs_key
def briefing():
    """Morning briefing, replaces the template summary"""
    if not _forced():
        cached = cache_get("__ai__", "briefing_resp", ttl_hours=0.5)
        if cached:
            return jsonify(cached)
    items = WatchlistItem.query.limit(12).all()
    earnings = market.earnings_many([i.symbol for i in items], wait=10)
    watch = []
    for a in watchlist_signals(items):
        entry = {"symbol": a["symbol"], "signal": a["signal"], "confidence": a["confidence"], "regime": a["regime"]["label"]}
        earn = earnings.get(a["symbol"])
        if earn and 0 <= (date.fromisoformat(earn) - market.today_et()).days <= 7:
            entry["earnings_in_7d"] = earn
        watch.append(entry)
    summary = ai.morning_briefing({"indices": fetch_index_data(), "watchlist": watch}, force=_forced())
    if not summary:
        return jsonify({"enabled": True, "summary": None})
    resp = {"enabled": True, "summary": summary, "source": "claude", "generated_at": stamp()}
    cache_set("__ai__", "briefing_resp", resp)
    return jsonify(resp)


@bp.get("/api/ai/signal-explanation/<ticker>")
@needs_key
def signal_explanation(ticker):
    found = watchlist_signals([WatchlistItem(symbol=validate.symbol(ticker))])
    text = ai.explain_signal(found[0], force=_forced()) if found else None
    return jsonify({"enabled": True, "explanation": text, "source": "claude" if text else None})


@bp.post("/api/ai/journal-review")
@needs_key
def journal_review():
    """Looks for patterns in the trade log"""
    keep = ("symbol", "action", "date", "shares", "price", "realized_pnl", "signal_triggered", "signal_type")
    trades = [{k: t.to_dict()[k] for k in keep} for t in TradeLog.query.order_by(TradeLog.date).all()][-300:]
    if not trades:
        return jsonify({"enabled": True, "result": None, "message": "No trades to review yet."})
    return jsonify({"enabled": True, "result": ai.journal_review(trades, force=validate.flag(validate.body().get("force")))})


@bp.post("/api/ai/watchlist-query")
@needs_key
def watchlist_query():
    """Answers a question about the watchlist"""
    query = validate.text(validate.body().get("query"), "Question", 500).strip()
    if not query:
        raise ApiError("Empty query.", enabled=True)
    rows = []
    for a in watchlist_signals(WatchlistItem.query.limit(30).all()):
        rows.append({"symbol": a["symbol"], "signal": a["signal"], "confidence": a["confidence"],
                     "regime": a["regime"]["label"], "trend": a["regime"]["direction"],
                     "rsi": next((s.get("rsi") for s in a["signals"] if s["name"] == "RSI"), None),
                     "weighted_score": a["weighted_score"]})
    return jsonify({"enabled": True, "result": ai.watchlist_query(query, rows) if rows else {"matches": []}})


def _stats(d, message):
    stats = d.get("stats")
    if not isinstance(stats, dict) or not stats:
        raise ApiError(message, enabled=True)
    return stats


@bp.post("/api/ai/backtest-postmortem")
@needs_key
def backtest_postmortem():
    d = validate.body()
    trades = d.get("trades") if isinstance(d.get("trades"), list) else []
    text = ai.backtest_postmortem(_stats(d, "No backtest stats provided."), trades, force=validate.flag(d.get("force")))
    return jsonify({"enabled": True, "explanation": text})


@bp.post("/api/ai/scoreboard-postmortem")
@needs_key
def scoreboard_postmortem():
    d = validate.body()
    text = ai.scoreboard_postmortem(_stats(d, "No stats provided."), force=validate.flag(d.get("force")))
    return jsonify({"enabled": True, "explanation": text})


@bp.get("/api/ai/timemachine-explain/<ticker>")
@needs_key
def timemachine_explain(ticker):
    """Explains one past signal and what happened after"""
    tm = time_machine(ticker, request.args)
    a = tm.get("analysis")
    keep = ("signal", "confidence", "regime", "signals", "weighted_score", "suggested_stop")
    text = ai.timemachine_explain({"analysis": {k: a.get(k) for k in keep} if a else None, "outcome": tm.get("outcome"),
                                   "availability": tm.get("availability")}, tm["symbol"], tm["as_of"], force=_forced())
    return jsonify({"enabled": True, "explanation": text})
