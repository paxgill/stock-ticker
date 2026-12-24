"""Input checks, profiles, presets, backup, restore and reset"""
import json
import sqlite3
from pathlib import Path

import fake_yahoo
import pytest
from sqlalchemy import create_engine
from sweep import steps, strict

from pgstock import config, database, market
from pgstock.models import AlertEvent, Lease, Preference, SignalSnapshot, db, utcnow


# Every route
@pytest.mark.parametrize("mode", ["ok", "down", "rate_limited"])
def test_every_route(client, app, mode):
    covered = set()
    urls = app.url_map.bind("localhost")
    if mode != "ok":
        fake_yahoo.set_mode(mode)
    for method, path, body in steps(fake_yahoo.expirations()[3].isoformat()):
        r = client.open(path, method=method, json=body)
        if r.mimetype == "application/json":
            data = strict(r.text)
        allowed = (200, 201) if mode == "ok" else (200, 201, 404, 409, 503)
        assert r.status_code in allowed, (method, path, r.text[:300])
        if r.status_code >= 400:
            assert data["error"] and data["code"] and "Traceback" not in data["error"], path
        covered.add((method, urls.match(path.split("?")[0], method)[0]))
        market.provider.blocked_until = 0 if mode == "ok" else market.provider.blocked_until
    every = {(m, r.endpoint) for r in app.url_map.iter_rules() for m in r.methods - {"HEAD", "OPTIONS"} if r.endpoint != "static"}
    assert every - covered == set(), "routes the sweep doesn't try"


def test_nothing_from_yahoo_gives_a_reason(client):
    client.post("/api/watchlist", json={"symbol": "AAPL"})
    fake_yahoo.set_mode("down")
    for path in ("/api/suggestions", "/api/heatmap", "/api/chart/AAPL", "/api/options/summary/AAPL"):
        r = client.get(path)
        assert r.status_code == 503 and r.json["code"] == "provider_down" and "Yahoo" in r.json["error"], path


# Bad input
BAD = [
    ("POST", "/api/watchlist", {}), ("POST", "/api/watchlist", {"symbol": ""}), ("POST", "/api/watchlist", {"symbol": "<img src=x>"}),
    ("POST", "/api/watchlist", {"symbol": "KO", "alert_price": "abc"}), ("POST", "/api/watchlist", {"symbol": "KO", "alert_direction": "sideways"}),
    ("PUT", "/api/watchlist/AAPL", {"alert_price": -1}), ("PUT", "/api/watchlist/AAPL", {"tier": "x"}), ("PUT", "/api/watchlist/AAPL", {"tags": ["a" * 300]}),
    ("POST", "/api/portfolio", {"symbol": "A", "shares": "lots", "cost_basis": 1}), ("POST", "/api/portfolio", {"symbol": "A", "shares": -5, "cost_basis": 1}),
    ("POST", "/api/portfolio", {"shares": 5, "cost_basis": 1}), ("POST", "/api/portfolio", {"symbol": "A", "shares": 5, "cost_basis": 1, "date_acquired": "soon"}),
    ("POST", "/api/trades", {"symbol": "A", "action": "Hodl", "shares": 1, "price": 1}), ("POST", "/api/trades", {"symbol": "A", "shares": "NaN", "price": 1}),
    ("POST", "/api/trades", {"symbol": "A", "shares": 1, "price": 1, "date": "2026-13-01"}), ("GET", "/api/trades?start=foo", None),
    ("GET", "/api/scoreboard?horizon=foo", None), ("POST", "/api/profiles", {"ma_weight": 9}), ("POST", "/api/profiles", {"rsi_overbought": "x"}),
    ("POST", "/api/profiles", {"rsi_oversold": 80}), ("POST", "/api/backtest", {}), ("POST", "/api/backtest", {"symbol": "A", "start": "x"}),
    ("POST", "/api/backtest", {"symbol": "A", "preset_key": "nope"}), ("POST", "/api/backtest", {"symbol": "A", "start": "2025-01-01", "end": "2024-01-01"}),
    ("POST", "/api/backtest/basket", {"symbols": ["AAPL"]}), ("POST", "/api/quote", {"tickers": "AAPL"}), ("POST", "/api/reset", {}),
    ("PUT", "/api/preferences", {"interval": "soon"}), ("PUT", "/api/preferences", {"density": "huge"}), ("POST", "/api/restore", {"hello": 1}),
    ("POST", "/api/scoreboard/backfill", {"lookback_days": "x"}), ("GET", "/api/chart/A B", None),
]


@pytest.mark.parametrize("method,path,body", BAD)
def test_bad_input_is_a_400(client, method, path, body):
    client.post("/api/watchlist", json={"symbol": "AAPL"})
    r = client.open(path, method=method, json=body)
    assert r.status_code == 400, r.text
    assert r.json["code"] == "bad_input" and r.json["error"]


def test_odd_bodies(client):
    for data in ("[1]", "nope", '"x"'):
        assert client.post("/api/watchlist", data=data, content_type="application/json").status_code == 400
    assert client.get("/api/nope").json["code"] == "not_found"
    assert client.get("/api/reset").status_code == 404
    assert client.put("/api/watchlist/NOPE", json={}).json["code"] == "not_found"
    assert client.post("/api/watchlist", json={"symbol": "ko"}).json["symbol"] == "KO"
    assert client.post("/api/watchlist", json={"symbol": "KO"}).status_code == 409


def test_import(client):
    r = client.post("/api/watchlist/import", json={"text": "aapl, MSFT;KO\nKO ZZZZ <b>"}).json
    assert r["added"] == 3 and {x["symbol"]: x["status"] for x in r["results"]} == {
        "AAPL": "added", "MSFT": "added", "KO": "added", "ZZZZ": "invalid", "<B>": "invalid"}


def test_tags(client):
    client.post("/api/watchlist", json={"symbol": "MSFT", "name": "Microsoft"})
    assert client.put("/api/watchlist/MSFT", json={"tags": ["core", "tech"]}).json["tags"] == ["core", "tech"]
    assert client.put("/api/watchlist/MSFT", json={"tags": ["don't sell", "a,b"]}).json["tags"] == ["don't sell", "a b"]


# Profiles
def test_presets_and_profiles(client):
    presets = client.get("/api/presets").json
    assert len(presets) == 5 and all("believes" in p and "weights" in p for p in presets)
    assert len(client.get("/api/strategies/presets").json["strategies"]) == 14
    p = client.post("/api/profiles/from-preset/trend_following", json={"is_active": True})
    assert p.status_code == 201 and p.json["preset_key"] == "trend_following" and p.json["is_active"]
    assert p.json["ma_weight"] == pytest.approx(0.55)
    assert client.post("/api/profiles/from-preset/nope", json={}).status_code == 404
    q = client.post("/api/profiles", json={"name": "Mine", "is_active": True}).json
    assert [x["is_active"] for x in client.get("/api/profiles").json] == [False, True]
    assert client.put(f"/api/profiles/{q['id']}", json={"ma_weight": 0.5}).status_code == 400
    assert client.post("/api/profiles/999/activate").status_code == 404
    assert [x["is_active"] for x in client.get("/api/profiles").json] == [False, True]      # a bad id changes nothing
    client.post(f"/api/profiles/{p.json['id']}/activate")
    assert [x["is_active"] for x in client.get("/api/profiles").json] == [True, False]


def test_suggestions(client):
    for s in ("AAPL", "MSFT", "NVDA", "TSLA", "KO", "F", "AMD", "JPM"):
        client.post("/api/watchlist", json={"symbol": s})
    out = client.get("/api/suggestions").json
    assert len(out) == 8
    assert {"regime", "confirmations", "suggested_stop", "families", "description", "tier"} <= set(out[0])
    order = [{"BUY": 0, "HOLD": 1, "SELL": 2}[s["signal"]] for s in out]
    assert order == sorted(order)


def test_backtest_routes(client):
    r = client.post("/api/backtest", json={"symbol": "AAPL", "preset_key": "trend_following", "cost_bps": 5})
    assert r.status_code == 200 and "hypothetical" in r.json["disclaimer"].lower() and r.json["profile_name"] == "Trend following"
    assert {"hit_rate", "profit_factor", "max_drawdown_pct", "exposure_pct", "total_return_pct", "buy_hold_return_pct"} <= set(r.json["stats"])
    # The first signals already have a full year behind them
    assert not any("full year of prices" in w for w in r.json["warnings"])
    assert client.post("/api/backtest", json={"symbol": "ZZZZ"}).status_code == 404
    assert client.post("/api/backtest", json={"symbol": "NEWCO"}).status_code == 404
    b = client.post("/api/backtest/basket", json={"symbols": ["AAPL", "KO", "F", "AMD", "ZZZZ"], "top_k": 2, "vol_target": 15})
    assert b.status_code == 200 and any("ZZZZ" in w for w in b.json["warnings"])


# Backup, restore, reset
@pytest.fixture
def used(client, app):
    """An app someone has been using"""
    client.post("/api/watchlist", json={"symbol": "AAPL", "tags": ["core"], "alert_direction": "above", "alert_price": 100})
    client.post("/api/profiles/from-preset/trend_following", json={"name": "Trendy"})
    for _ in range(2):          # two identical lots are allowed
        client.post("/api/portfolio", json={"symbol": "AAPL", "shares": 5, "cost_basis": 100})
    client.post("/api/trades", json={"symbol": "AAPL", "action": "Buy", "shares": 5, "price": 100, "date": "2025-01-02",
                                     "signal_triggered": True, "signal_type": "BUY", "signal_confidence": 71})
    client.put("/api/preferences", json={"interval": 60})
    with app.app_context():
        db.session.add(AlertEvent(symbol="AAPL", direction="above", threshold=1, price=2))
        db.session.add(SignalSnapshot(symbol="AAPL", snapshot_date=utcnow().date(), profile_key="active"))
        db.session.commit()
    return client


def contents(client):
    b = client.get("/api/backup").json
    b.pop("exported_at")
    for rows in b.values():
        for r in rows if isinstance(rows, list) else []:
            r.pop("id"), r.pop("created_at")
    return b


def test_restoring_a_backup_onto_itself_changes_nothing(used):
    before = contents(used)
    r = used.post("/api/restore", json=used.get("/api/backup").json).json
    assert r["ok"] and r["skipped"] == [] and r["counts"] == {"watchlist": 0, "profiles": 0, "portfolio": 0, "trades": 0, "preferences": 1}
    assert contents(used) == before


@pytest.mark.parametrize("mode", ["merge", "replace"])
def test_backup_brings_everything_back(used, mode):
    before, file = contents(used), used.get("/api/backup").json
    used.post("/api/reset", json={"confirm": "RESET"})
    if mode == "replace":
        used.post("/api/watchlist", json={"symbol": "KO"})
    used.post(f"/api/restore?mode={mode}", json=file)
    assert contents(used) == before            # tags, preset, signal flags and the active profile included


def test_restore_skips_bad_rows_and_says_so(client):
    r = client.post("/api/restore", json={
        "watchlist": [{"symbol": "KO"}, {"symbol": "<script>"}, 5], "profiles": [{"name": "x", "ma_weight": 9}],
        "portfolio": [{"symbol": "KO", "shares": -1, "cost_basis": 1}],
        "trades": [{"symbol": "KO", "action": "<img>", "shares": 1, "price": 1, "date": "2025-01-01"}],
        "preferences": {"alert_webhook": "http://127.0.0.1/x", "density": "compact"}}).json
    assert r["counts"] == {"watchlist": 1, "profiles": 0, "portfolio": 0, "trades": 0, "preferences": 1}
    assert [s["section"] for s in r["skipped"]] == ["watchlist", "watchlist", "profiles", "portfolio", "trades", "preferences"]
    assert all(s["reason"] for s in r["skipped"])


def test_replace_with_a_useless_file_keeps_the_data(used):
    before = contents(used)
    r = used.post("/api/restore?mode=replace", json={"watchlist": [{"symbol": "<>"}], "trades": []})
    assert r.status_code == 400 and contents(used) == before


def test_reset_clears_every_table(used, app):
    used.post("/api/quote", json={"tickers": ["AAPL"]})
    assert used.post("/api/reset", json={"confirm": "reset"}).status_code == 400
    r = used.post("/api/reset", json={"confirm": "RESET"}).json
    assert r["cleared"]["portfolio"] == 2 and r["cleared"]["signal_snapshots"] == 1 and r["cleared"]["alert_events"] == 1
    with app.app_context():
        for m in db.Model.__subclasses__():
            assert m is Lease or m.query.count() == 0, m


def test_health(client):
    client.post("/api/quote", json={"tickers": ["AAPL"]})
    h = client.get("/api/health").json
    assert h["ok"] is True and h["version"] and h["yfinance_age_s"] >= 0


# Databases from before
def test_a_database_from_the_old_version_opens_unchanged(tmp_path, make_app):
    path = tmp_path / "test.db"
    con = sqlite3.connect(path)
    con.executescript((Path(__file__).parent / "old_database.sql").read_text())
    tables = [t for (t,) in con.execute("select name from sqlite_master where type='table'")]
    dump = lambda c: {t: c.execute(f"select * from {t} order by 1").fetchall() for t in tables if t != "fmp_cache"}
    before = dump(con)
    con.close()
    client = make_app().test_client()
    con = sqlite3.connect(path)
    assert dump(con) == before
    con.close()
    w = client.get("/api/watchlist").json
    assert w[0]["tags"] == ["core", "tech"] and w[0]["alert_price"] == 150
    assert client.get("/api/profiles").json[0]["preset_key"] == "trend_following"
    assert client.get("/api/portfolio/lots").json[0]["open_shares"] == 6
    assert client.get("/api/preferences").json["interval"] == "60"
    assert client.get("/api/scoreboard").json["empty"] is False
    assert client.get("/api/alerts/events").json
    assert client.post("/api/scoreboard/backfill", json={}).status_code == 200


def test_missing_columns_are_added(tmp_path, make_app):
    con = sqlite3.connect(tmp_path / "test.db")
    con.execute("create table watchlist (id integer primary key, symbol varchar(16) unique not null, name varchar(100), "
                "tier varchar(20), notes text, alert_direction varchar(10), alert_price float, created_at datetime)")
    con.execute("insert into watchlist (symbol, created_at) values ('KO', '2024-01-01 00:00:00.000000')")
    con.commit()
    con.close()
    assert make_app().test_client().get("/api/watchlist").json[0]["tags"] == []


def test_upsert_many_rows(ctx):
    database.upsert(Preference, [{"key": f"k{i}", "value": "a"} for i in range(2000)], ["key"])
    database.upsert(Preference, [{"key": f"k{i}", "value": "b"} for i in range(2000)], ["key"])
    assert Preference.query.filter_by(value="b").count() == 2000


def test_json_never_has_nan(app):
    with app.app_context():
        out = app.json.dumps({"a": float("nan"), "b": [float("inf"), 1.5]})
    assert json.loads(out) == {"a": None, "b": [None, 1.5]}


def test_postgres_addresses_use_the_installed_driver(monkeypatch):
    for url in ("postgres://u:p@h/db", "postgresql://u:p@h/db"):
        monkeypatch.setenv("DATABASE_URL", url)
        assert config.database_url() == "postgresql+psycopg2://u:p@h/db"
        assert create_engine(config.database_url()).driver == "psycopg2"
