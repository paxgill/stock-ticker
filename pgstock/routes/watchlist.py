import re

from flask import Blueprint, jsonify
from sqlalchemy.exc import IntegrityError

from .. import validate
from ..models import WatchlistItem, db
from ..quotes import get_quotes
from ..validate import ApiError

bp = Blueprint("watchlist", __name__)


def _find(sym):
    # Not validated, so a bad ticker saved by an older version can still be removed
    item = WatchlistItem.query.filter_by(symbol=sym.upper()).first()
    if item is None:
        raise ApiError("That ticker isn't in your watchlist.", "not_found")
    return item


def _apply(item, d):
    if "name" in d:
        item.name = validate.text(d["name"], "Name", 100)
    if "tier" in d:
        item.tier = validate.choice(d["tier"], validate.TIERS, "Tier", "Active Watch")
    if "notes" in d:
        item.notes = validate.text(d["notes"], "Notes")
    if "alert_direction" in d:
        way = d["alert_direction"]
        item.alert_direction = validate.choice(way, ("above", "below"), "Alert direction") if way else None
    if "alert_price" in d:
        price = d["alert_price"]
        item.alert_price = None if price in (None, "") else validate.number(price, "Alert price", above=0)
    if "tags" in d:
        item.tags = validate.tags(d["tags"])


@bp.get("/api/watchlist")
def get_watchlist():
    return jsonify([i.to_dict() for i in WatchlistItem.query.order_by(WatchlistItem.created_at, WatchlistItem.id).all()])


@bp.post("/api/watchlist")
def add():
    d = validate.body()
    sym = validate.symbol(d.get("symbol"))
    if WatchlistItem.query.filter_by(symbol=sym).first():
        raise ApiError("already exists", "conflict")
    item = WatchlistItem(symbol=sym)
    _apply(item, d)
    db.session.add(item)
    try:
        db.session.commit()
    except IntegrityError:
        raise ApiError("already exists", "conflict") from None
    return jsonify(item.to_dict()), 201


@bp.put("/api/watchlist/<symbol>")
def update(symbol):
    item = _find(symbol)
    _apply(item, validate.body())
    db.session.commit()
    return jsonify(item.to_dict())


@bp.delete("/api/watchlist/<symbol>")
def delete(symbol):
    db.session.delete(_find(symbol))
    db.session.commit()
    return jsonify({"ok": True})


@bp.post("/api/watchlist/import")
def bulk_import():
    """Adds tickers from pasted text (commas, spaces or new lines)"""
    words = dict.fromkeys(w for w in re.split(r"[\s,;]+", validate.text(validate.body().get("text"), "Text", 20_000).upper()) if w)
    if len(words) > 200:
        raise ApiError("That's more than 200 tickers at once.")
    have = {w.symbol for w in WatchlistItem.query.all()}
    good = [w for w in words if validate.SYMBOL_RE.fullmatch(w)]
    quotes = get_quotes([w for w in good if w not in have], max_age=3600)
    have = {s for (s,) in db.session.query(WatchlistItem.symbol)}      # that took a while, so look again
    results = []
    for sym in words:
        q = quotes.get(sym) or {}
        if sym in have:
            results.append({"symbol": sym, "status": "exists"})
        elif q.get("price") is not None:
            db.session.add(WatchlistItem(symbol=sym, name=sym))
            results.append({"symbol": sym, "status": "added", "price": q["price"]})
        else:
            # If Yahoo is down we don't know whether it exists, so say that
            down = q.get("code") in ("rate_limited", "provider_down")
            results.append({"symbol": sym[:20], "status": "invalid",
                            "reason": q["error"] if down else "No such ticker"})
    try:
        db.session.commit()
    except IntegrityError:
        raise ApiError("Your watchlist changed during the import. Try again.", "conflict") from None
    return jsonify({"results": results, "added": sum(r["status"] == "added" for r in results)})
