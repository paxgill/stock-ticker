"""The page itself, health, login, preferences, backup, restore and reset"""
import json
from collections import Counter
from datetime import datetime, timezone

from flask import Blueprint, Response, current_app, jsonify, request, session
from sqlalchemy.exc import IntegrityError

from .. import ai, config, market, validate, web
from ..alerts import check_webhook
from ..database import cache_get, cache_set, set_prefs
from ..models import (
    AlertEvent,
    AnalysisProfile,
    FMPCache,
    PortfolioPosition,
    Preference,
    PricesDaily,
    QuoteCache,
    SignalSnapshot,
    TradeLog,
    WatchlistItem,
    db,
    utcnow,
)
from ..presets import DEFAULT_PROFILE, PRESETS
from ..validate import ApiError

bp = Blueprint("system", __name__)


@bp.get("/")
def index():
    page, allowed = current_app.extensions["assets"].index()
    if current_app.config["APP_PASSWORD"] and not web.logged_in(current_app):
        page = page.replace("<html ", "<html data-locked ", 1)        # so it doesn't ask for data yet
    return Response(page, mimetype="text/html", headers={
        "Cache-Control": "no-cache", "Content-Security-Policy": f"{web.CSP}; script-src-elem 'self' {allowed}"})


@bp.get("/api/health")
def health():
    """For uptime monitors"""
    db_ok, age = True, None
    try:
        newest = db.session.query(db.func.max(QuoteCache.fetched_at)).scalar()
        if newest:
            age = round((utcnow() - newest).total_seconds())
    except Exception:
        db.session.rollback()
        db_ok = False
    return jsonify({"ok": db_ok, "db": db_ok, "yfinance_age_s": age, "version": config.VERSION,
                    "ai_enabled": ai.ai_enabled()})


def _note_provider(state):
    """Each worker has its own view of Yahoo, so the latest success is shared through the database"""
    shared = cache_get("__yahoo__", "last_success", 24 * 30)
    mine = state["last_success"]
    if mine and (not shared or mine > shared):
        cache_set("__yahoo__", "last_success", mine)
        return mine
    return shared or mine


@bp.get("/api/data-status")
def data_status():
    state = market.provider.snapshot()
    return jsonify({**state, "last_success": _note_provider(state)})


# Login
@bp.get("/api/session")
def session_status():
    needed = bool(current_app.config["APP_PASSWORD"])
    return jsonify({"auth_required": needed, "authenticated": not needed or web.logged_in(current_app)})


@bp.post("/api/login")
def login():
    if current_app.config["APP_PASSWORD"] and not web.try_login(current_app, validate.body().get("password")):
        raise ApiError("Wrong password.", "auth_required")
    return jsonify({"ok": True})


@bp.post("/api/logout")
def logout():
    session.clear()
    return jsonify({"ok": True})


# Preferences
def _check_pref(key, value) -> str:
    if not isinstance(key, str) or not key or len(key) > 50 or key != validate.text(key, "Setting"):
        raise ApiError("That setting name isn't valid.")
    if key == "interval":
        return str(validate.number(value, "Refresh interval", 30, 86400, integer=True))
    if key == "density":
        return validate.choice(value, ("compact", "expanded"), "Density")
    if key == "alert_webhook":
        url = str(value or "").strip()
        if url:
            check_webhook(url)
        return url
    if isinstance(value, (dict, list)):
        raise ApiError(f"The setting '{key}' has to be text or a number.")
    return validate.text(value, f"The setting '{key}'", 2000)


@bp.get("/api/preferences")
def get_preferences():
    return jsonify({"interval": "300", "density": "compact", **{p.key: p.value for p in Preference.query.all()}})


@bp.put("/api/preferences")
def update_preferences():
    set_prefs({k: _check_pref(k, v) for k, v in validate.body().items()})
    return jsonify({"ok": True})


# Backup, restore, reset
@bp.get("/api/backup")
def backup():
    data = {
        "version": 2, "exported_at": datetime.now(timezone.utc).isoformat(),
        "watchlist": [i.to_dict() for i in WatchlistItem.query.all()],
        "profiles": [p.to_dict() for p in AnalysisProfile.query.all()],
        "portfolio": [p.to_dict() for p in PortfolioPosition.query.all()],
        "trades": [t.to_dict() for t in TradeLog.query.all()],
        "preferences": {p.key: p.value for p in Preference.query.all()},
    }
    return Response(json.dumps(web.clean_json(data), indent=2, allow_nan=False), mimetype="application/json",
                    headers={"Content-Disposition": "attachment; filename=terminal_backup.json"})


def _watch_row(d):
    price = d.get("alert_price")
    return dict(symbol=validate.symbol(d.get("symbol")), name=validate.text(d.get("name"), "Name", 100),
                tier=validate.choice(d.get("tier"), validate.TIERS, "Tier", "Active Watch"),
                notes=validate.text(d.get("notes"), "Notes"), tags=validate.tags(d.get("tags")),
                alert_direction=validate.choice(d["alert_direction"], ("above", "below"), "Alert direction")
                if d.get("alert_direction") else None,
                alert_price=validate.number(price, "Alert price", above=0) if price is not None else None)


def _profile_row(d):
    key = d.get("preset_key")
    return dict(validate.profile_fields(d, {"name": "Restored Profile", **DEFAULT_PROFILE}),
                preset_key=key if isinstance(key, str) and key in PRESETS else None)


def _position_row(d):
    return dict(symbol=validate.symbol(d.get("symbol"), 10), shares=validate.number(d.get("shares"), "Shares", above=0, hi=1e12),
                cost_basis=validate.number(d.get("cost_basis"), "Cost basis", lo=0, hi=1e12),
                date_acquired=validate.day(d.get("date_acquired"), "Date acquired"), notes=validate.text(d.get("notes"), "Notes"))


def _trade_row(d):
    opt = lambda k, label: validate.number(d[k], label) if d.get(k) is not None else None
    return dict(symbol=validate.symbol(d.get("symbol"), 10), action=validate.choice(d.get("action"), validate.ACTIONS, "Action"),
                shares=validate.number(d.get("shares"), "Shares", above=0, hi=1e12),
                price=validate.number(d.get("price"), "Price", lo=0, hi=1e12),
                date=validate.day(d.get("date"), "Date") or market.today_et(), notes=validate.text(d.get("notes"), "Notes"),
                signal_triggered=validate.flag(d.get("signal_triggered")),
                signal_type=validate.text(d["signal_type"], "Signal type", 10) if d.get("signal_type") else None,
                signal_confidence=opt("signal_confidence", "Signal confidence"), realized_pnl=opt("realized_pnl", "Realized P&L"))


SECTIONS = {"watchlist": (WatchlistItem, _watch_row), "profiles": (AnalysisProfile, _profile_row),
            "portfolio": (PortfolioPosition, _position_row), "trades": (TradeLog, _trade_row)}


@bp.post("/api/restore")
def restore():
    """Loads a backup. merge adds what's missing, replace clears those sections first.

    A row that doesn't make sense is skipped and listed. Nothing is saved until every row was read.
    """
    mode = validate.choice(request.args.get("mode"), ("merge", "replace"), "Mode", "merge")
    d = validate.body()
    if not any(k in d for k in (*SECTIONS, "preferences")):
        raise ApiError("That doesn't look like a backup from this app.")
    rows, skipped, was_active = {}, [], None
    for name, (_, read) in SECTIONS.items():
        if name not in d:
            continue
        if not isinstance(d[name], list):
            raise ApiError(f"'{name}' in the backup has to be a list.")
        rows[name] = []
        for i, item in enumerate(d[name]):
            try:
                if not isinstance(item, dict):
                    raise ApiError("Not a valid row.")
                rows[name].append(read(item))
                if name == "profiles" and item.get("is_active"):
                    was_active = rows[name][-1]
            except ApiError as e:
                label = item.get("symbol") or item.get("name") if isinstance(item, dict) else None
                skipped.append({"section": name, "row": i + 1, "item": str(label or "")[:40], "reason": e.message})
    prefs = {}
    raw_prefs = d.get("preferences") or {}
    if not isinstance(raw_prefs, dict):
        raise ApiError("'preferences' in the backup has to be an object.")
    for k, v in raw_prefs.items():
        try:
            prefs[k] = _check_pref(k, v)
        except ApiError as e:
            skipped.append({"section": "preferences", "row": None, "item": str(k)[:40], "reason": e.message})
    if mode == "replace" and not any(rows.values()) and not prefs:
        raise ApiError("There is nothing usable in that backup, so nothing was replaced.", skipped=skipped)

    counts = {}
    for name, new in rows.items():
        model = SECTIONS[name][0]
        if mode == "replace":
            model.query.delete()
        # Rows that already exist are only added as often as the backup has more of them
        fields = ("symbol",) if name == "watchlist" else tuple(new[0]) if new else ()
        have = Counter(tuple(_same_form(getattr(m, f)) for f in fields) for m in model.query.all())
        added = 0
        for r in new:
            key = tuple(_same_form(r[f]) for f in fields)
            if have[key] > 0:
                if name != "watchlist":
                    have[key] -= 1
                continue
            if name == "watchlist":
                have[key] += 1
            db.session.add(model(**r))
            added += 1
        counts[name] = added
    try:
        db.session.flush()
        _one_active(was_active)
        if mode == "replace" and "preferences" in d:
            Preference.query.delete()
        db.session.commit()
    except IntegrityError:               # another tab added the same ticker in the meantime
        raise ApiError("Your data changed while restoring, so nothing was restored. Try again.", "conflict") from None
    if prefs:
        set_prefs(prefs)
    counts["preferences"] = len(prefs)
    return jsonify({"ok": True, "counts": counts, "skipped": skipped})


def _same_form(v):
    """Missing notes and empty notes count as the same thing"""
    return round(v, 6) if isinstance(v, float) else (v or None)


def _one_active(wanted):
    """Exactly one profile stays active: the one from the backup, or the one that was"""
    profiles = AnalysisProfile.query.order_by(AnalysisProfile.id).all()
    if not profiles:
        return
    pick = None
    if wanted:
        pick = next((p for p in reversed(profiles) if all(_same_form(getattr(p, k)) == _same_form(v) for k, v in wanted.items())), None)
    pick = pick or next((p for p in profiles if p.is_active), profiles[0])
    for p in profiles:
        p.is_active = p is pick


@bp.post("/api/reset")
def reset():
    """Deletes everything the user made, and every cache built from it"""
    if validate.body().get("confirm") != "RESET":
        raise ApiError('Send {"confirm": "RESET"} to delete everything.')
    cleared = {}
    for model in (WatchlistItem, AnalysisProfile, PortfolioPosition, TradeLog, Preference, AlertEvent,
                  SignalSnapshot, PricesDaily, QuoteCache, FMPCache):
        cleared[model.__tablename__] = model.query.delete()
    db.session.commit()
    return jsonify({"ok": True, "cleared": cleared})
