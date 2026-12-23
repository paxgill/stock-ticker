import socket
import threading

import pytest
from flask import jsonify

from pgstock import alerts, web
from pgstock.validate import ApiError

EVIL = {"Origin": "https://evil.example"}


# Other websites
def test_no_cors_headers(client):
    r = client.get("/api/backup", headers=EVIL)
    assert "Access-Control-Allow-Origin" not in r.headers


@pytest.mark.parametrize("headers", [EVIL, {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"},
                                     {"Origin": "null"}, {"Origin": "http://localhost:9999"}])
def test_writes_from_elsewhere_are_blocked(client, headers):
    client.post("/api/watchlist", json={"symbol": "KO"})
    for r in (client.delete("/api/watchlist/KO", headers=headers), client.post("/api/reset", json={"confirm": "RESET"}, headers=headers)):
        assert r.status_code == 403 and r.json["code"] == "forbidden_origin"
    assert len(client.get("/api/watchlist").json) == 1


def test_our_own_page_and_scripts_can_write(client):
    ours = {"Origin": "http://localhost", "Sec-Fetch-Site": "same-origin"}
    assert client.post("/api/watchlist", json={"symbol": "KO"}, headers=ours).status_code == 201
    assert client.post("/api/watchlist", json={"symbol": "F"}).status_code == 201


def test_allowed_hosts(make_app):
    c = make_app(ALLOWED_HOSTS=["127.0.0.1", "localhost", "[::1]"]).test_client()
    for host, status in (("localhost:5000", 200), ("127.0.0.1:5000", 200), ("[::1]:5000", 200), ("evil.example", 403)):
        assert c.get("/api/watchlist", headers={"Host": host}).status_code == status


def test_headers(client):
    r = client.get("/")
    csp = r.headers["Content-Security-Policy"]
    assert "script-src 'self';" in csp and "frame-ancestors 'none'" in csp
    assert r.headers["X-Content-Type-Options"] == "nosniff"


def test_bad_symbol_from_an_old_database_can_be_deleted(client, app):
    from pgstock.models import WatchlistItem, db
    with app.app_context():
        db.session.add(WatchlistItem(symbol="<B>X"))
        db.session.commit()
    assert client.delete("/api/watchlist/%3CB%3EX").status_code == 200


# Password
@pytest.fixture
def locked(make_app):
    web._failures.clear()
    return make_app(APP_PASSWORD="hunter2").test_client()


def test_password(locked):
    assert locked.get("/api/session").json == {"auth_required": True, "authenticated": False}
    assert locked.get("/api/watchlist").json["code"] == "auth_required"
    assert locked.get("/api/watchlist").status_code == 401
    assert locked.get("/").status_code == 200 and locked.get("/api/health").status_code == 200
    assert locked.post("/api/login", json={"password": "wrong"}).status_code == 401
    r = locked.post("/api/login", json={"password": "hunter2"})
    cookie = r.headers["Set-Cookie"]
    assert r.status_code == 200 and "HttpOnly" in cookie and "SameSite=Lax" in cookie and "Secure" not in cookie
    assert locked.get("/api/watchlist").status_code == 200
    assert locked.get("/api/session").json["authenticated"] is True
    locked.post("/api/logout")
    assert locked.get("/api/watchlist").status_code == 401


def test_late_answer_does_not_undo_a_logout(locked, monkeypatch):
    """A request that was still running during a logout used to send the login cookie again"""
    started, go = threading.Event(), threading.Event()

    def slow():
        started.set()
        go.wait(10)
        return jsonify([])
    monkeypatch.setitem(locked.application.view_functions, "watchlist.get_watchlist", slow)
    r = locked.post("/api/login", json={"password": "hunter2"})
    cookie = r.headers["Set-Cookie"].split(";")[0]
    late = []
    t = threading.Thread(target=lambda: late.append(locked.application.test_client(use_cookies=False)
                                                    .get("/api/watchlist", headers={"Cookie": cookie})))
    t.start()
    assert started.wait(10)
    gone = locked.post("/api/logout").headers["Set-Cookie"]
    go.set()
    t.join(10)
    assert "pgstock=;" in gone and late[0].status_code == 200
    assert "Set-Cookie" not in late[0].headers
    for h in late[0].headers.getlist("Set-Cookie"):          # what the browser would do with it
        locked.set_cookie("pgstock", h.split(";")[0].partition("=")[2])
    assert locked.get("/api/watchlist").status_code == 401


def test_cookie_is_secure_behind_https(locked):
    r = locked.post("/api/login", json={"password": "hunter2"}, headers={"X-Forwarded-Proto": "https"})
    assert "Secure" in r.headers["Set-Cookie"]


def test_widget_token(locked):
    assert locked.get("/api/watchlist", headers={"Authorization": "Bearer hunter2"}).status_code == 200
    assert locked.get("/api/watchlist", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_guessing_is_slowed_down(locked):
    for _ in range(5):
        locked.post("/api/login", json={"password": "x"})
    r = locked.post("/api/login", json={"password": "hunter2"})
    assert r.status_code == 401 and "Too many" in r.json["error"]


def test_changing_the_password_logs_everyone_out(make_app):
    web._failures.clear()
    a = make_app(APP_PASSWORD="one").test_client()
    cookie = a.post("/api/login", json={"password": "one"}).headers["Set-Cookie"].split(";")[0]
    b = make_app(APP_PASSWORD="two").test_client()
    assert b.get("/api/watchlist", headers={"Cookie": cookie}).status_code == 401


def test_no_password_needed_by_default(client):
    assert client.get("/api/session").json == {"auth_required": False, "authenticated": True}


# Webhook
def resolve_to(monkeypatch, *addresses):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", (x, 443)) for x in addresses])


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.5", "192.168.1.1", "169.254.169.254", "0.0.0.0", "100.64.0.1", "::1",
                                     "fd00::1", "fe80::1%eth0", "::ffff:127.0.0.1", "64:ff9b::7f00:1", "224.0.0.1"])
def test_webhook_cannot_reach_private_addresses(client, monkeypatch, address):
    resolve_to(monkeypatch, address)
    r = client.put("/api/preferences", json={"alert_webhook": "https://hooks.example/x"})
    assert r.status_code == 400 and "public internet" in r.json["error"]


def test_webhook_with_one_private_address_is_refused(monkeypatch):
    resolve_to(monkeypatch, "93.184.216.34", "127.0.0.1")
    with pytest.raises(ApiError):
        alerts.check_webhook("https://hooks.example/x")


@pytest.mark.parametrize("url", ["http://hooks.example/x", "ftp://hooks.example", "https://", "https://u:p@hooks.example/", "nope", "https://x:abc/"])
def test_webhook_must_be_https(client, monkeypatch, url):
    resolve_to(monkeypatch, "93.184.216.34")
    assert client.put("/api/preferences", json={"alert_webhook": url}).status_code == 400


def test_good_webhook_is_saved_and_can_be_cleared(client, monkeypatch):
    resolve_to(monkeypatch, "93.184.216.34")
    assert client.put("/api/preferences", json={"alert_webhook": "https://hooks.example/x?y=1"}).status_code == 200
    assert client.get("/api/preferences").json["alert_webhook"] == "https://hooks.example/x?y=1"
    assert client.put("/api/preferences", json={"alert_webhook": ""}).status_code == 200


class FakePool:
    status, seen = 200, None

    def __init__(self, host, port, **kw):
        FakePool.seen = {"host": host, "port": port, **kw}

    def request(self, method, target, **kw):
        FakePool.seen.update(method=method, target=target, **kw)
        return type("R", (), {"status": FakePool.status, "release_conn": lambda self: None})()

    def close(self):
        pass


def test_webhook_goes_to_the_checked_address_without_redirects(client, monkeypatch):
    resolve_to(monkeypatch, "93.184.216.34")
    monkeypatch.setattr(alerts.urllib3, "HTTPSConnectionPool", FakePool)
    assert client.post("/api/alerts/test-webhook", json={}).json == {"ok": False, "error": "Set a webhook address first."}
    client.put("/api/preferences", json={"alert_webhook": "https://hooks.example/x?y=1"})
    monkeypatch.setattr(FakePool, "status", 200)
    assert client.post("/api/alerts/test-webhook", json={}).json == {"ok": True, "error": None}
    s = FakePool.seen
    assert (s["host"], s["server_hostname"], s["target"], s["redirect"]) == ("93.184.216.34", "hooks.example", "/x?y=1", False)
    for status, word in ((302, "redirect"), (500, "500")):
        monkeypatch.setattr(FakePool, "status", status)
        r = client.post("/api/alerts/test-webhook", json={}).json
        assert r["ok"] is False and word in r["error"]
