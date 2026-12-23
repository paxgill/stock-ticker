"""The parts every request goes through: JSON, errors, headers, origin checks and login"""
import hashlib
import hmac
import logging
import math
import time
from datetime import timedelta
from urllib.parse import urlsplit

import numpy as np
from flask import jsonify, request, session
from flask.json.provider import DefaultJSONProvider
from flask.sessions import SecureCookieSessionInterface
from werkzeug.exceptions import HTTPException
from werkzeug.routing import IntegerConverter

from .assets import Assets, shrink
from .models import db
from .validate import MAX_ID, ApiError

log = logging.getLogger("pgstock.requests")
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")
OPEN_PATHS = {"/api/session", "/api/login", "/api/logout", "/api/health"}


def clean_json(x):
    """Swaps NaN and Infinity for None, since they aren't valid JSON"""
    if isinstance(x, dict):
        return {k: clean_json(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean_json(v) for v in x]
    if isinstance(x, np.generic):
        x = x.item()
    return None if isinstance(x, float) and not math.isfinite(x) else x


class RowId(IntegerConverter):
    """Ids too big for the database are a 404, not a crash"""
    def __init__(self, map, *args, **kwargs):
        super().__init__(map, *args, **{"max": MAX_ID, **kwargs})


class SafeJSON(DefaultJSONProvider):
    def dumps(self, obj, **kwargs):
        try:
            return super().dumps(obj, allow_nan=False, **kwargs)
        except (ValueError, TypeError):
            return super().dumps(clean_json(obj), allow_nan=False, **kwargs)


class Sessions(SecureCookieSessionInterface):
    """Marks the cookie secure when the visitor is on https, also behind a proxy"""
    def get_cookie_secure(self, app):
        return request.is_secure or request.headers.get("X-Forwarded-Proto", "").split(",")[0].strip() == "https"


def _check_host(app):
    """Stops a website from pointing its own domain at this computer to read the data"""
    allowed = app.config["ALLOWED_HOSTS"]
    if allowed:
        host = request.host.rsplit(":", 1)[0] if not request.host.endswith("]") else request.host
        if host not in allowed:
            raise ApiError("This address isn't allowed.", "forbidden_origin")


def _check_origin():
    """Changes have to come from our own page. Scripts and widgets send neither header.

    Another site can't read a GET, but it could still use up AI credits or Yahoo's limit with one.
    """
    site = request.headers.get("Sec-Fetch-Site")
    if request.method in ("GET", "HEAD", "OPTIONS"):
        if site in ("cross-site", "same-site") and request.path.startswith("/api/"):
            raise ApiError("That request came from another website, so it was blocked.", "forbidden_origin")
        return
    origin = request.headers.get("Origin")
    if site in ("cross-site", "same-site") or (origin and urlsplit(origin).netloc != request.host):
        raise ApiError("That request came from another website, so it was blocked.", "forbidden_origin")


# Login, only used when APP_PASSWORD is set
_failures: dict = {}


def _same(a, b):
    return hmac.compare_digest(str(a or "").encode("utf-8", "replace"), str(b or "").encode("utf-8", "replace"))


def logged_in(app) -> bool:
    if session.get("ok"):
        return True
    # For the phone widget and scripts, which can't use the login page
    header = request.headers.get("Authorization", "").encode("latin-1", "replace").decode("utf-8", "replace")
    if header.startswith("Bearer "):
        who = request.remote_addr or "?"
        if _locked(who):
            return False
        if _same(header[7:], app.config["APP_PASSWORD"]):
            return True
        _failed(who)
    return False


def _locked(who):
    count, last = _failures.get(who, (0, 0.0))
    return count >= 5 and time.monotonic() - last < min(300, 5 * 2 ** (count - 5))


def _failed(who):
    if len(_failures) > 1000:
        _failures.clear()
    _failures[who] = (_failures.get(who, (0, 0.0))[0] + 1, time.monotonic())


def try_login(app, password) -> bool:
    who = request.remote_addr or "?"
    if _locked(who):
        raise ApiError("Too many wrong passwords. Wait a bit and try again.", "auth_required")
    if not _same(password, app.config["APP_PASSWORD"]):
        _failed(who)
        return False
    _failures.pop(who, None)
    session.permanent = True
    session["ok"] = True
    return True


def register(app):
    app.json = SafeJSON(app)
    app.url_map.converters["int"] = RowId
    app.session_interface = Sessions()
    app.extensions["assets"] = assets = Assets(app.static_folder)
    app.view_functions["static"] = assets.send
    password = app.config["APP_PASSWORD"]
    # Built from the password so every worker agrees, and a new password logs everyone out
    app.secret_key = hashlib.scrypt(password.encode() or b"none", salt=b"pgstock-session", n=2 ** 14, r=8, p=1)
    app.config.update(SESSION_COOKIE_NAME="pgstock", SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                      PERMANENT_SESSION_LIFETIME=timedelta(days=30),
                      SESSION_REFRESH_EACH_REQUEST=False)      # an answer still on its way would undo a logout

    @app.before_request
    def guard():
        _check_host(app)
        _check_origin()
        if (app.config["APP_PASSWORD"] and request.path.startswith("/api/") and request.path not in OPEN_PATHS
                and not logged_in(app)):
            raise ApiError("Log in first.", "auth_required")

    @app.after_request
    def finish(resp):
        resp.headers.setdefault("Content-Security-Policy", CSP)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        if request.path.startswith("/api/"):
            resp.headers.setdefault("Cache-Control", "no-store")
        path = request.path.encode("unicode_escape").decode()      # a line break would fake a log entry
        log.info("%s %s -> %s", request.method, path, resp.status_code)
        return shrink(resp)

    @app.errorhandler(ApiError)
    def api_error(e):
        db.session.rollback()
        return jsonify({"error": e.message, "code": e.code, **e.extra}), e.status

    @app.errorhandler(HTTPException)
    def http_error(e):
        if not request.path.startswith("/api/"):
            return e
        code = {404: "not_found", 405: "bad_input", 413: "bad_input"}.get(e.code, "bad_input" if e.code < 500 else "server_error")
        text = {404: "Not found.", 405: "That method isn't allowed here.", 413: "That file is too big."}.get(e.code, e.description)
        return jsonify({"error": text, "code": code}), e.code

    @app.errorhandler(Exception)
    def crash(e):
        db.session.rollback()
        app.logger.exception("%s %s failed", request.method, request.path)
        return jsonify({"error": "Something went wrong on the server. The log has the details.", "code": "server_error"}), 500
