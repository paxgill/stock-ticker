"""Price alerts, the webhook, and the background thread that runs them.

Every worker process has the thread, but only the one holding the "alert-engine"
lease does anything. If it dies, another takes over when the lease runs out.
"""
import ipaddress
import json
import logging
import os
import socket
import threading
from datetime import timedelta
from urllib.parse import urlsplit

import certifi
import urllib3

from . import market
from .database import drop_expired_leases, get_pref, refresh_interval, take_lease
from .indicators import round_price
from .models import AlertEvent, SignalSnapshot, WatchlistItem, db, utcnow
from .quotes import fresh_prices
from .validate import ApiError

log = logging.getLogger(__name__)
REPEAT_AFTER = 3600       # the same alert fires at most once an hour
NAT64 = ipaddress.ip_network("64:ff9b::/96")


# Webhook
def _public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    ip = getattr(ip, "ipv4_mapped", None) or getattr(ip, "sixtofour", None) or ip
    if ip.version == 6 and ip in NAT64:
        ip = ipaddress.ip_address(int(ip) & 0xFFFFFFFF)
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def check_webhook(url: str):
    """Returns (parsed URL, public IP address), or raises ApiError.

    Without this, whoever can change settings could make the server call things on its
    own network.
    """
    url = str(url or "").strip()
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port or 443
    except ValueError:
        raise ApiError("That webhook address isn't a valid URL.") from None
    if parts.scheme != "https" or not host:
        raise ApiError("The webhook address has to start with https://.")
    if parts.username or parts.password or len(url) > 1000:
        raise ApiError("That webhook address isn't a valid URL.")
    try:
        found = {i[4][0] for i in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    except (OSError, UnicodeError):
        raise ApiError(f"Couldn't find {host}. Check the webhook address.") from None
    if not found or not all(_public(a) for a in found):
        raise ApiError("The webhook has to be on the public internet, not on this computer or its network.")
    return parts, sorted(found, key=lambda a: ":" in a)[0]


def send_webhook(url: str, payload: dict) -> str | None:
    """Posts the payload. Returns None if it worked, or what went wrong.

    It connects to the exact address that was checked, and doesn't follow redirects.
    """
    try:
        parts, address = check_webhook(url)
    except ApiError as e:
        return e.message
    target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    pool = urllib3.HTTPSConnectionPool(
        address, parts.port or 443, server_hostname=parts.hostname, assert_hostname=parts.hostname,
        cert_reqs="CERT_REQUIRED", ca_certs=certifi.where(), timeout=urllib3.Timeout(6), retries=False)
    try:
        r = pool.request("POST", target, body=json.dumps(payload), redirect=False, preload_content=False,
                         headers={"Content-Type": "application/json", "Host": parts.netloc, "User-Agent": "pgstock"})
        status = r.status
        r.release_conn()
    except (urllib3.exceptions.HTTPError, OSError, ValueError) as e:
        log.warning("alert webhook failed: %s", type(e).__name__)
        return "Couldn't connect to the webhook."
    finally:
        pool.close()
    if 200 <= status < 300:
        return None
    return "The webhook tried to redirect, which isn't allowed." if 300 <= status < 400 else f"The webhook answered with an error ({status})."


def alert_payload(event) -> dict:
    money = lambda x: f"${x:,.2f}" if x >= 1 else f"${x:.4g}"
    line = f"{event.symbol} is {event.direction} {money(event.threshold)} (now {money(event.price)})"
    return {"symbol": event.symbol, "direction": event.direction, "threshold": event.threshold,
            "price": event.price, "at": event.created_at.isoformat(),
            "text": line, "content": line}             # what Slack and Discord show


# Alerts
def check_alerts_once() -> int:
    """Checks every alert against a price from the last few minutes. Returns how many fired.

    If there's no recent price for a ticker its alert is skipped, since an old price could
    set it off by mistake.
    """
    items = [w for w in WatchlistItem.query.all() if w.alert_direction in ("above", "below") and w.alert_price]
    prices = fresh_prices([w.symbol for w in items], min(300, refresh_interval())) if items else {}
    url = get_pref("alert_webhook", "")
    fired = 0
    for w in items:
        price = prices.get(w.symbol)
        if price is None or not (price >= w.alert_price if w.alert_direction == "above" else price <= w.alert_price):
            continue
        same = (AlertEvent.symbol == w.symbol, AlertEvent.direction == w.alert_direction,
                AlertEvent.threshold == w.alert_price)
        if AlertEvent.query.filter(*same, AlertEvent.created_at > utcnow() - timedelta(seconds=REPEAT_AFTER)).first():
            continue
        # Two workers can get this far at once, and only one gets the lease
        if not take_lease(f"alert:{w.symbol}:{w.alert_direction}:{w.alert_price:g}", 60, renew=False):
            continue
        event = AlertEvent(symbol=w.symbol, direction=w.alert_direction, threshold=w.alert_price, price=round_price(price))
        db.session.add(event)
        db.session.commit()
        fired += 1
        log.info("alert fired: %s %s %g (price %g)", w.symbol, w.alert_direction, w.alert_price, price)
        if url:
            send_webhook(url, alert_payload(event))
    return fired


def capture_daily_snapshot():
    """Saves one signal per ticker after the close. Runs once per trading day."""
    from .history import capture_live_snapshots
    now = market.now_et()
    if now.weekday() >= 5 or (now.hour, now.minute) < (16, 5) or not WatchlistItem.query.first():
        return
    if SignalSnapshot.query.filter_by(snapshot_date=now.date(), source="live").first():
        return
    lease = f"snapshot:{now.date()}"
    if not take_lease(lease, 1800, renew=False):       # try again in half an hour if Yahoo is down
        return
    written = capture_live_snapshots()
    if market.provider.status == "ok":
        take_lease(lease, 12 * 3600)                   # done for today, also on holidays
    if written:
        log.info("saved %d live signals for %s", written, now.date())


def tick() -> bool:
    """One round of background work. False if another process is in charge."""
    if not take_lease("alert-engine", 2 * refresh_interval() + 120):
        return False
    check_alerts_once()
    capture_daily_snapshot()
    drop_expired_leases()
    return True


def _loop(app, stop):
    wait = 5
    while not stop.wait(wait):
        with app.app_context():
            try:
                tick()
            except Exception:
                log.exception("alert loop error")
                db.session.rollback()
            try:
                wait = max(60, refresh_interval())
            except Exception:
                wait = 300


def start_engine(app):
    """Starts the background thread once per process"""
    if app.config["DISABLE_ALERT_ENGINE"] or app.extensions.get("alert_engine") == os.getpid():
        return
    app.extensions["alert_engine"] = os.getpid()
    app.extensions["alert_stop"] = threading.Event()
    threading.Thread(target=_loop, args=(app, app.extensions["alert_stop"]), daemon=True, name="alert-engine").start()
