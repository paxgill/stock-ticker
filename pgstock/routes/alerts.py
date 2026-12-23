from flask import Blueprint, jsonify

from .. import validate
from ..alerts import check_alerts_once, send_webhook
from ..database import get_pref
from ..models import AlertEvent, db, utcnow

bp = Blueprint("alerts", __name__)


@bp.get("/api/alerts/events")
def events():
    """Alerts that haven't been seen yet, newest first"""
    rows = AlertEvent.query.filter_by(seen=False).order_by(AlertEvent.created_at.desc()).limit(50).all()
    return jsonify([e.to_dict() for e in rows])


@bp.post("/api/alerts/events/seen")
def seen():
    AlertEvent.query.filter_by(seen=False).update({"seen": True})
    db.session.commit()
    return jsonify({"ok": True})


@bp.post("/api/alerts/check")
def check_now():
    return jsonify({"fired": check_alerts_once()})


@bp.post("/api/alerts/test-webhook")
def test_webhook():
    """Sends a test message to the saved webhook, or to one that isn't saved yet"""
    url = str(validate.body().get("url") or get_pref("alert_webhook", "") or "")
    if not url:
        return jsonify({"ok": False, "error": "Set a webhook address first."})
    line = "Test from PG Stock Analysis. Your alerts will show up here."
    error = send_webhook(url, {"symbol": "TEST", "test": True, "text": line, "content": line, "at": utcnow().isoformat()})
    return jsonify({"ok": error is None, "error": error})
