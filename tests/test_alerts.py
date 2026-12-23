import threading
from datetime import datetime, timedelta

import fake_yahoo
import pytest

from pgstock import alerts, database, market
from pgstock.models import AlertEvent, Lease, QuoteCache, SignalSnapshot, db, utcnow
from pgstock.quotes import save_quotes


@pytest.fixture
def watch(client):
    def add(sym, way, price):
        client.post("/api/watchlist", json={"symbol": sym, "alert_direction": way, "alert_price": price})
    return add


def test_fires_once_an_hour(client, app, watch):
    watch("MSFT", "above", 0.01)
    assert client.post("/api/alerts/check").json == {"fired": 1}
    assert [e["symbol"] for e in client.get("/api/alerts/events").json] == ["MSFT"]
    assert client.post("/api/alerts/check").json == {"fired": 0}
    with app.app_context():
        AlertEvent.query.update({"created_at": utcnow() - timedelta(minutes=61)})
        Lease.query.delete()
        db.session.commit()
    assert client.post("/api/alerts/check").json == {"fired": 1}
    client.post("/api/alerts/events/seen", json={})
    assert client.get("/api/alerts/events").json == []


def test_old_quotes_are_not_used(client, app, watch):
    # A month-old price of 50 used to set off "below 100" and hide "above 100"
    watch("AAPL", "above", 100)
    watch("KO", "below", 40)
    with app.app_context():
        old = utcnow() - timedelta(days=30)
        save_quotes({"AAPL": {"price": 50}, "KO": {"price": 30}}, {"AAPL": old, "KO": old})
    client.post("/api/alerts/check")
    assert [e["symbol"] for e in client.get("/api/alerts/events").json] == ["AAPL"]


def test_no_alert_without_a_recent_price(client, app, watch):
    watch("KO", "below", 1000)
    with app.app_context():
        save_quotes({"KO": {"price": 30}}, {"KO": utcnow() - timedelta(hours=2)})
    fake_yahoo.set_mode("down")
    assert client.post("/api/alerts/check").json == {"fired": 0}


def test_webhook_gets_the_alert(client, watch, monkeypatch, app):
    sent = []
    monkeypatch.setattr(alerts, "send_webhook", lambda url, payload: sent.append((url, payload)))
    with app.app_context():
        database.set_prefs({"alert_webhook": "https://hooks.example/x"})
    watch("AAPL", "above", 100)
    client.post("/api/alerts/check")
    url, p = sent[0]
    assert p["symbol"] == "AAPL" and p["price"] == 190 and p["threshold"] == 100 and "AAPL is above $100.00" in p["content"]


# One process in charge
def as_process(monkeypatch, name):
    monkeypatch.setattr(database, "process_id", lambda: name)


def test_only_one_process_runs_the_loop(ctx, monkeypatch):
    as_process(monkeypatch, "a")
    assert alerts.tick() is True
    as_process(monkeypatch, "b")
    assert alerts.tick() is False
    as_process(monkeypatch, "a")
    assert alerts.tick() is True
    Lease.query.update({"expires_at": utcnow() - timedelta(seconds=1)})        # a died
    db.session.commit()
    as_process(monkeypatch, "b")
    assert alerts.tick() is True


def test_a_lease_goes_to_one_thread(app):
    got = []

    def grab(i):
        with app.app_context():
            got.append(database.take_lease("x", 60, renew=False))
    threads = [threading.Thread(target=grab, args=(i,)) for i in range(8)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert got.count(True) == 1 and len(got) == 8


def test_interval_setting_is_read_inside_the_loop(app, monkeypatch):
    waits = []

    class Stop:
        def wait(self, s):
            waits.append(s)
            return len(waits) > 1
    with app.app_context():
        database.set_prefs({"interval": "900"})
    alerts._loop(app, Stop())
    assert waits == [5, 900]


# Daily snapshot
def at(monkeypatch, *when):
    monkeypatch.setattr(market, "now_et", lambda: datetime(*when, tzinfo=market.NY))


def test_daily_snapshot(client, app, monkeypatch):
    client.post("/api/watchlist", json={"symbol": "AAPL"})
    last = market.daily("AAPL").index[-1]
    with app.app_context():
        at(monkeypatch, last.year, last.month, last.day, 15, 0)
        alerts.capture_daily_snapshot()
        assert SignalSnapshot.query.count() == 0
        at(monkeypatch, last.year, last.month, last.day, 16, 30)
        alerts.capture_daily_snapshot()
        alerts.capture_daily_snapshot()
        row = SignalSnapshot.query.one()
        assert row.source == "live" and row.snapshot_date == last.date() and row.had_ma200


def test_holiday_does_not_refetch_all_evening(client, app, monkeypatch):
    client.post("/api/watchlist", json={"symbol": "AAPL"})
    last = market.daily("AAPL").index[-1]
    day = last + timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    at(monkeypatch, day.year, day.month, day.day, 16, 30)       # a weekday with no bar
    with app.app_context():
        alerts.capture_daily_snapshot()
        assert SignalSnapshot.query.count() == 0
        market.reset()
        n = len(fake_yahoo.state["requests"])
        alerts.capture_daily_snapshot()
        assert len(fake_yahoo.state["requests"]) == n


def test_engine_starts_once_and_not_when_disabled(make_app):
    app = make_app()
    alerts.start_engine(app)
    assert "alert_stop" not in app.extensions
    app.config["DISABLE_ALERT_ENGINE"] = False
    alerts.start_engine(app)
    first = app.extensions["alert_stop"]
    alerts.start_engine(app)
    assert app.extensions["alert_stop"] is first
    first.set()


def test_quote_table_is_shared(client, app):
    client.post("/api/quote", json={"tickers": ["AAPL"]})
    with app.app_context():
        assert QuoteCache.query.count() == 1
