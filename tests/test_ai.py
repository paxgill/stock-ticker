"""AI features with no key and with a fake one. Nothing here calls the real API."""
import os
import subprocess
import sys

import pytest

from pgstock import ai

SIGNAL = {"symbol": "AAPL", "signal": "BUY", "confidence": 71, "signals": [], "families": {}, "regime": {"label": "Trending / calm"}}


def test_everything_is_none_without_a_key():
    assert ai.ai_enabled() is False
    assert ai.morning_briefing({"indices": []}) is None
    assert ai.explain_signal(SIGNAL) is None
    assert ai.journal_review([{"symbol": "AAPL"}]) is None
    assert ai.watchlist_query("oversold?", [{"symbol": "AAPL"}]) is None
    assert ai.backtest_postmortem({"trades": 1}, []) is None
    assert ai.ask("sys", "user") is None


def test_endpoints_say_disabled(client):
    for path in ("briefing", "signal-explanation/AAPL", "timemachine-explain/AAPL"):
        r = client.get(f"/api/ai/{path}")
        assert r.status_code == 200 and r.json == {"enabled": False}
    for path in ("journal-review", "backtest-postmortem", "scoreboard-postmortem", "watchlist-query"):
        r = client.post(f"/api/ai/{path}", json={})
        assert r.status_code == 200 and r.json == {"enabled": False}
    assert client.get("/api/ai/status").json == {"enabled": False, "model": ai.MODEL}
    assert "summary" in client.get("/api/market-summary").json


def test_model_comes_from_the_environment():
    show = [sys.executable, "-c", "from pgstock import ai; print(ai.MODEL)"]
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    run = lambda **env: subprocess.run(show, cwd=root, env={**os.environ, **env}, capture_output=True, text=True).stdout.strip()
    assert run() == ai.DEFAULT_MODEL == "claude-haiku-5-5"
    assert run(ANTHROPIC_MODEL="claude-fable-5") == "claude-fable-5"


def test_fences_and_disclaimer():
    assert ai._strip_fences("```json\n{\"a\":1}\n```") == '{"a":1}'
    assert ai._strip_fences("plain") == "plain"
    d = ai.with_disclaimer("Some note.")
    assert "not financial advice" in d.lower() and d.startswith("Some note.")
    assert ai.with_disclaimer(d) == d


@pytest.fixture
def answers(monkeypatch):
    """Turns AI on with a canned answer. Set answers.text, read answers.calls."""
    class Fake:
        text, calls = "The engine leans bullish.", 0

        def __call__(self, system, user, max_tokens, feature):
            self.calls += 1
            return self.text
    fake = Fake()
    monkeypatch.setattr(ai, "ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(ai, "_request", fake)
    return fake


def test_explanation_is_cached(ctx, answers):
    text = ai.explain_signal(SIGNAL)
    assert "not financial advice" in text.lower()
    ai.explain_signal({**SIGNAL, "confidence": 73})        # rounds to the same 70
    assert answers.calls == 1
    ai.explain_signal(SIGNAL, force=True)
    assert answers.calls == 2


def test_watchlist_query_parses_json_and_drops_made_up_tickers(answers):
    answers.text = '```json\n{"matches":[{"symbol":"AAPL","reason":"oversold"}]}\n```'
    assert ai.watchlist_query("q", [{"symbol": "AAPL"}])["matches"][0]["symbol"] == "AAPL"
    answers.text = '{"matches":[{"symbol":"FAKE","reason":"x"}]}'
    assert ai.watchlist_query("q", [{"symbol": "AAPL"}])["matches"] == []
    answers.text = "sorry, no"
    assert ai.watchlist_query("q", [{"symbol": "AAPL"}]) is None


def test_endpoints_with_a_key(client, answers):
    client.post("/api/watchlist", json={"symbol": "AAPL"})
    assert client.get("/api/ai/briefing").json["source"] == "claude"
    n = answers.calls
    assert client.get("/api/ai/briefing").json["summary"] and answers.calls == n
    assert client.get("/api/ai/signal-explanation/aapl").json["explanation"]
    assert client.get("/api/ai/timemachine-explain/AAPL?as_of=2025-06-02").json["explanation"]
    assert client.get("/api/ai/timemachine-explain/AAPL").status_code == 400
    assert client.post("/api/ai/journal-review", json={}).json["message"] == "No trades to review yet."
    client.post("/api/trades", json={"symbol": "AAPL", "shares": 1, "price": 1})
    answers.text = '{"observations": ["Do you hold losers longer?"]}'
    assert client.post("/api/ai/journal-review", json={}).json["result"]["observations"]
    assert client.post("/api/ai/watchlist-query", json={}).status_code == 400
    assert client.post("/api/ai/backtest-postmortem", json={}).status_code == 400
    assert client.post("/api/ai/backtest-postmortem", json={"stats": {"trades": 3}}).json["explanation"]
    assert client.post("/api/ai/scoreboard-postmortem", json={"stats": {"ic": 0}}).json["explanation"]


# The request itself
class Reply:
    def __init__(self, status=200, **data):
        self.status_code, self.data = status, data

    def json(self):
        return self.data


def ok(text="Hi.", stop="end_turn"):
    return Reply(content=[{"type": "thinking", "thinking": "hm"}, {"type": "text", "text": text}], stop_reason=stop,
                 usage={"input_tokens": 1, "output_tokens": 2})


def post_with(monkeypatch, *replies):
    sent, queue = [], list(replies)

    def post(url, headers, json, timeout):
        sent.append((headers, dict(json)))
        return queue.pop(0)
    monkeypatch.setattr(ai, "ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(ai.requests, "post", post)
    return sent


def test_request_format(monkeypatch):
    sent = post_with(monkeypatch, ok())
    assert ai.ask("sys", "user", 300) == "Hi."
    headers, body = sent[0]
    assert headers["x-api-key"] == "test-key" and headers["anthropic-version"] == "2023-06-01"
    assert body["model"] == ai.MODEL and body["output_config"] == {"effort": "low"}
    assert body["max_tokens"] >= 1500                       # room to think, or the answer comes back empty


def test_older_models_without_effort(monkeypatch):
    sent = post_with(monkeypatch, Reply(400), ok())
    assert ai.ask("sys", "user") == "Hi." and "output_config" not in sent[1][1]


@pytest.mark.parametrize("reply", [Reply(500), Reply(401), ok(stop="refusal"), ok(stop="max_tokens"), Reply(content=[])])
def test_failures_give_none(monkeypatch, reply):
    post_with(monkeypatch, reply)
    assert ai.ask("sys", "user") is None
