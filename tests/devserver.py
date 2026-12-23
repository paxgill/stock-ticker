"""Runs the real app on made-up market data, for UI work and manual testing.

    python tests/devserver.py --port 5055
    python tests/devserver.py --port 5055 --mode down
    python tests/devserver.py --port 5055 --empty --db /tmp/my.db

Nothing here touches data/terminal.db. Without --empty it starts with a small
watchlist, portfolio and trade log. While it runs, change how Yahoo behaves with
POST /__mock__/ok, /__mock__/down or /__mock__/rate_limited.
"""
import argparse
import os
import sys
import tempfile
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

parser = argparse.ArgumentParser()
parser.add_argument("--port", type=int, default=5055)
parser.add_argument("--mode", default="ok", choices=["ok", "down", "rate_limited"])
parser.add_argument("--db", help="SQLite file to use, a temp one by default")
parser.add_argument("--empty", action="store_true", help="start with no data, for onboarding")


def seed(client):
    for sym, tags in [("AAPL", ["core"]), ("MSFT", ["core"]), ("NVDA", ["ai"]), ("TSLA", ["dad's pick"]),
                      ("AMD", ["ai"]), ("KO", []), ("F", []), ("JPM", [])]:
        client.post("/api/watchlist", json={"symbol": sym, "name": sym})
        client.put(f"/api/watchlist/{sym}", json={"tags": tags})
    client.put("/api/watchlist/AAPL", json={"alert_direction": "above", "alert_price": 100})
    client.post("/api/profiles/from-preset/trend_following", json={"is_active": True})
    day = lambda n: (date.today() - timedelta(days=n)).isoformat()
    for sym, sh, cost in [("AAPL", 10, 150), ("NVDA", 20, 90), ("KO", 40, 66)]:
        client.post("/api/portfolio", json={"symbol": sym, "shares": sh, "cost_basis": cost, "date_acquired": day(200)})
    for sym, act, sh, px, ago in [("AAPL", "Buy", 10, 150, 200), ("AAPL", "Sell", 4, 180, 90),
                                  ("TSLA", "Short", 5, 300, 60), ("TSLA", "Cover", 5, 260, 20)]:
        client.post("/api/trades", json={"symbol": sym, "action": act, "shares": sh, "price": px, "date": day(ago)})


if __name__ == "__main__":
    args = parser.parse_args()
    path = os.path.abspath(args.db or os.path.join(tempfile.mkdtemp(prefix="pgstock-dev-"), "dev.db"))
    os.environ["DATABASE_URL"] = "sqlite:///" + path

    import fake_yahoo
    fake_yahoo.install()

    from app import app

    @app.route("/__mock__/<mode>", methods=["POST"])
    def mock_mode(mode):
        fake_yahoo.set_mode(mode)
        return {"mode": mode}

    if not args.empty and not os.path.exists(path + ".seeded"):
        seed(app.test_client())
        open(path + ".seeded", "w").close()
    fake_yahoo.set_mode(args.mode)
    print(f"Fake-data server on http://127.0.0.1:{args.port}  db={path}", flush=True)
    app.run(host="127.0.0.1", port=args.port, threaded=True)
