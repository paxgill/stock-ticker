"""Browser tests. They need Chrome and Playwright and are skipped without them.

    pip install playwright && pytest tests/ui
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
DEVSERVER = os.path.join(os.path.dirname(HERE), "devserver.py")
CHROME = os.environ.get("CHROME_PATH") or next(filter(None, map(shutil.which, ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"))), None)
VIEWS = ["dashboard", "signals", "heatmap", "correlation", "portfolio", "journal", "backtest", "scoreboard", "optsig"]


def pytest_collection_modifyitems(items):
    try:
        import playwright  # noqa: F401
        why = None if CHROME else "Chrome is not installed (set CHROME_PATH)"
    except ImportError:
        why = "playwright is not installed"
    for item in items:
        if str(item.path).startswith(HERE):
            item.add_marker(pytest.mark.ui)
            if why:
                item.add_marker(pytest.mark.skip(reason=why))


def pytest_configure(config):
    config.addinivalue_line("markers", "ui: needs a browser")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self, *args, **env):
        self.port = free_port()
        self.url = f"http://localhost:{self.port}"
        clean = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "APP_PASSWORD")}
        self.proc = subprocess.Popen([sys.executable, DEVSERVER, "--port", str(self.port), *args], env={**clean, **env},
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(150):
            try:
                urllib.request.urlopen(self.url + "/api/health", timeout=2)
                return
            except OSError:
                time.sleep(0.2)
        raise RuntimeError("the dev server did not start")

    def call(self, method, path, body=None):
        r = urllib.request.Request(self.url + path, None if body is None else json.dumps(body).encode(),
                                   {"Content-Type": "application/json"}, method=method)
        with urllib.request.urlopen(r, timeout=120) as res:
            return json.load(res)

    def get(self, path):
        return self.call("GET", path)

    def stop(self):
        self.proc.terminate()
        self.proc.wait(10)


@pytest.fixture(scope="session")
def server():
    s = Server("--empty")
    yield s
    s.stop()


@pytest.fixture
def empty(server):
    server.call("POST", "/__mock__/ok")
    server.call("POST", "/api/reset", {"confirm": "RESET"})
    return server


@pytest.fixture
def seeded(empty):
    s = empty
    s.call("POST", "/api/watchlist/import", {"text": "AAPL MSFT NVDA TSLA KO"})
    s.call("PUT", "/api/watchlist/AAPL", {"tags": ["core", "don't sell"], "notes": "hello", "alert_direction": "above", "alert_price": 100})
    s.call("POST", "/api/profiles", {"name": "Mine", "is_active": True})
    for sym, sh, cost in (("AAPL", 10, 150), ("NVDA", 20, 90), ("KO", 40, 66)):
        s.call("POST", "/api/portfolio", {"symbol": sym, "shares": sh, "cost_basis": cost, "date_acquired": "2026-01-05"})
    for act, sh, px, d in (("Buy", 10, 150, "2026-01-05"), ("Sell", 4, 170, "2026-03-05"), ("Sell", 3, 140, "2026-05-05")):
        s.call("POST", "/api/trades", {"symbol": "AAPL", "action": act, "shares": sh, "price": px, "date": d})
    return s


@pytest.fixture(scope="session")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROME)
        yield b
        b.close()


@pytest.fixture
def open_page(browser):
    """open_page(url, width=, theme=, sw=, errors_ok=) -> page. Any console error fails the test unless errors_ok."""
    made = []

    def go(url, width=1280, theme="dark", sw=False, errors_ok=False, storage=None, init=None, wait=True):
        ctx = browser.new_context(viewport={"width": width, "height": 844 if width < 500 else 900}, has_touch=width < 500,
                                  is_mobile=width < 500, service_workers="allow" if sw else "block", accept_downloads=True)
        ctx.set_default_timeout(20000)
        items = {"pg_theme": theme, **(storage or {})}
        # Only set once, so a test can check what the page saved
        ctx.add_init_script("if(!sessionStorage.t){sessionStorage.t=1;for(const[k,v]of Object.entries(%s))localStorage.setItem(k,v)}" % json.dumps(items))
        if init:
            ctx.add_init_script(init)
        page = ctx.new_page()
        page.errors = []
        page.on("pageerror", lambda e: page.errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: page.errors.append(m.text) if m.type == "error" else None)
        made.append((ctx, page, errors_ok))
        page.goto(url)
        if wait:
            page.wait_for_selector(".view:not([hidden]), .setup, .gate, .boot-error")
        return page
    yield go
    problems = []
    for ctx, page, ok in made:
        if not ok:
            problems += page.errors
        ctx.close()
    assert not problems, problems


def settle(page, timeout=60):
    """Waits until nothing on screen says it is loading"""
    end = time.time() + timeout
    while page.locator(".view:not([hidden]) .state-loading, dialog[open] .state-loading").count():
        assert time.time() < end, "still loading"
        page.wait_for_timeout(80)
    page.wait_for_timeout(120)


def goto(page, view):
    page.evaluate("v => { location.hash = v }", view)
    page.wait_for_selector(f"#view-{view}:not([hidden])")
    settle(page)


def press(page, name, **data):
    """Runs a data-click action, for things that have no visible button on every size"""
    page.evaluate("([n, d]) => { const b = document.createElement('button'); b.dataset.click = n; Object.assign(b.dataset, d);"
                  " document.body.append(b); b.click(); b.remove() }", [name, data])
