"""Layout, contrast, hostile text, failures, login, offline and updating from the old version"""
import json
import os
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from conftest import HERE, VIEWS, Server, goto, press, settle

OVERFLOW = """() => { const w = innerWidth, bad = [], root = document.querySelector('dialog[open]') || document.querySelector('.view:not([hidden])');
  for (const e of root.querySelectorAll('*')) { const r = e.getBoundingClientRect();
    if (r.width && r.right > w + 1 && !e.closest('.scroll-x, .tabs, .rail, .sr, .code, .js-plotly-plot')) bad.push(e.tagName + '.' + e.className) }
  return document.documentElement.scrollWidth > w ? ['page', ...bad] : bad }"""

# Text against the colour behind it. Skips pictures, disabled controls and text over partly see-through boxes we cannot resolve.
CONTRAST = """() => { const cv = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
  const rgba = c => { cv.clearRect(0, 0, 1, 1); cv.fillStyle = c; cv.fillRect(0, 0, 1, 1); return [...cv.getImageData(0, 0, 1, 1).data] };
  const lum = ([r, g, b]) => { const f = v => (v /= 255) <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; return .2126 * f(r) + .7152 * f(g) + .0722 * f(b) };
  const bad = new Set(), root = document.querySelector('dialog[open]') || document.body;
  for (const e of root.querySelectorAll('*')) {
    if (e.closest('svg, .sr, .skip, [disabled], fieldset:disabled, .js-plotly-plot') || ![...e.childNodes].some(n => n.nodeType === 3 && n.data.trim())) continue;
    const r = e.getBoundingClientRect(); if (!r.width) continue;
    const s = getComputedStyle(e); if (s.visibility === 'hidden') continue;
    const layers = []; for (let p = e; p; p = p.parentElement) { const b = rgba(getComputedStyle(p).backgroundColor); if (b[3]) layers.push(b); if (b[3] === 255) break }
    let bg = [255, 255, 255]; for (const l of layers.reverse()) { const a = l[3] / 255; bg = bg.map((v, i) => v * (1 - a) + l[i] * a) }
    const a = lum(rgba(s.color)), b = lum(bg), c = (Math.max(a, b) + .05) / (Math.min(a, b) + .05), px = parseFloat(s.fontSize), big = px >= 24 || (px >= 18.6 && s.fontWeight >= 700);
    if (c < (big ? 3 : 4.5)) bad.add(`${c.toFixed(2)} ${e.tagName}.${e.className} "${e.textContent.trim().slice(0, 24)}"`) }
  return [...bad] }"""


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("width", [390, 768, 1280])
def test_every_page_fits_and_reads(seeded, open_page, width, theme):
    seeded.call("POST", "/api/scoreboard/backfill", {"lookback_days": 180})
    page = open_page(seeded.url, width=width, theme=theme)
    page.wait_for_selector("[data-card=AAPL] .live")
    page.wait_for_timeout(1500)
    for v in VIEWS:
        goto(page, v)
        if v == "backtest":
            page.click("#bt-run")
            page.wait_for_selector("#bt-equity-chart .main-svg")
        if v == "optsig":
            page.click(".strat >> nth=0")
            settle(page)
        assert page.evaluate(OVERFLOW) == [], v
        assert page.evaluate(CONTRAST) == [], v
    for name, data in (("openSettings", {"tab": "general"}), ("openSettings", {"tab": "profiles"}), ("openSettings", {"tab": "alerts"}), ("openSettings", {"tab": "data"}),
                       ("openAlerts", {}), ("openWidget", {}), ("openCompare", {}), ("newProfile", {}), ("chart", {"sym": "AAPL"}), ("history", {"sym": "AAPL"}), ("openSizing", {}), ("editTicker", {"sym": "AAPL"})):
        press(page, name, **data)
        page.wait_for_selector("dialog[open]")
        settle(page)
        assert page.evaluate(OVERFLOW) == [], (name, data)
        assert page.evaluate(CONTRAST) == [], (name, data)
        page.keyboard.press("Escape")
        page.wait_for_selector("dialog[open]", state="detached")
    assert page.evaluate("[...document.querySelectorAll('*')].filter(e => [...e.attributes].some(a => a.name.startsWith('on'))).length") == 0
    names = page.evaluate("[...document.querySelectorAll('button, a, input:not([type=hidden]), select, textarea')].filter(e => e.offsetParent && !(e.textContent.trim() || e.getAttribute('aria-label') || e.labels?.length || e.title)).map(e => e.outerHTML.slice(0, 120))")
    assert names == [], "controls without a name"


PAYLOADS = [
    "<img src=x onerror=window.__xss=1>", "\"><svg/onload=window.__xss=1>", "x');window.__xss=1//", "' autofocus onfocus=window.__xss=1 x='",
    "</textarea><script>window.__xss=1</script>", "javascript:window.__xss=1", "`${window.__xss=1}`", "{{constructor.constructor('window.__xss=1')()}}",
]


@pytest.mark.parametrize("payload", PAYLOADS)
def test_hostile_text_from_the_server_stays_text(seeded, open_page, payload):
    """Puts the payload into every string of every answer, so no field is forgotten"""
    KEEP = {"density", "interval", "provider", "backup"}

    def poison(v, key=None):
        if isinstance(v, dict):
            return {k: poison(x, k) for k, x in v.items()}
        if isinstance(v, list):
            return [poison(x, key) for x in v]
        if not isinstance(v, str) or key in KEEP:
            return v
        return payload if key in ("url", "headline", "notes", "name", "title", "action") else v + payload

    def answer(route):
        r = route.fetch()
        if "json" not in r.headers.get("content-type", "") or r.status != 200:
            route.fulfill(response=r)
            return
        d = r.json()
        if "/api/news/" in route.request.url:
            d = {"articles": [{"headline": "h", "url": "u", "source": "s", "time_ago": "1h", "sentiment": "bull"}]}
        if "/api/filings/" in route.request.url:
            d = {"enabled": True, "reason": None, "filings": [{"form": "4", "filed": "2026-01-01", "title": "t", "url": "u"}]}
        route.fulfill(response=r, json=poison(d))
    page = open_page(seeded.url, errors_ok=True, init=None)
    page.wait_for_selector("[data-card=AAPL] .live")
    page.route("**/api/**", answer)
    page.reload()
    page.wait_for_selector("[data-card]")
    clean = "() => window.__xss === undefined && !document.querySelector('img[src=x], main script, dialog script, svg[onload], [onfocus], [onerror], a[href^=\"javascript\"]')"
    for v in VIEWS:
        goto(page, v)
        page.wait_for_timeout(150)
        if v == "backtest":
            page.click("#bt-run")
            page.wait_for_selector("#bt-headline, #bt-result .state-error")
        if v == "optsig":
            page.click(".strat >> nth=0")
            settle(page)
        assert page.evaluate(clean), v
    sym = page.evaluate("document.querySelector('.idea .sym-btn, [data-sym]')?.dataset.sym || 'AAPL'")
    for name, data in (("chart", {"sym": sym}), ("openAlerts", {}), ("openSettings", {"tab": "profiles"}), ("openSettings", {"tab": "alerts"}), ("openPalette", {}), ("openCompare", {}), ("signalDetail", {"sym": sym}), ("editTicker", {"sym": sym}), ("openWidget", {})):
        press(page, name, **data)
        page.wait_for_timeout(250)
        if name == "chart":
            for t in ("company", "options", "moves"):
                page.click(f"#ct-tab-{t}")
                page.wait_for_timeout(500)
                assert page.evaluate(clean), t
        assert page.evaluate(clean), name
        page.evaluate("document.querySelectorAll('dialog[open]').forEach(d => d.close())")
    assert not [e for e in page.errors if e.startswith("pageerror")], page.errors


def test_hostile_text_saved_by_the_user(seeded, open_page):
    for p in PAYLOADS:
        seeded.call("PUT", "/api/watchlist/AAPL", {"tags": [p.replace(",", ""), "dad's pick"], "notes": p})
        page = open_page(seeded.url)
        page.wait_for_selector("[data-card=AAPL] .live")
        page.locator(".strip .tag").first.click()
        assert page.locator("[data-card]").count() == 1
        page.click("[data-card=AAPL] [data-click=editTicker]")
        assert page.input_value("#td-notes") == p.replace("\r", "")
        assert page.evaluate("window.__xss") is None


def test_rate_limited(open_page):
    s = Server("--mode", "rate_limited")
    try:
        page = open_page(s.url, errors_ok=True)
        page.wait_for_selector("[data-card=AAPL]")
        page.wait_for_selector("#rail-provider >> text=Yahoo is limiting requests")
        assert "limiting" in page.inner_text("#view-dashboard")
        for v in ("signals", "heatmap"):
            goto(page, v)
            assert page.locator(f"#view-{v} .state").count() == 1, v
            assert "limiting" in page.inner_text(f"#view-{v} .state").lower(), v
    finally:
        s.stop()


def test_try_again_after_a_failure(seeded, open_page):
    page = open_page(seeded.url, errors_ok=True)
    page.wait_for_selector("[data-card=AAPL]")
    page.route("**/api/heatmap", lambda r: r.fulfill(status=503, json={"error": "Yahoo is limiting requests.", "code": "rate_limited"}))
    goto(page, "heatmap")
    page.unroute("**/api/heatmap")
    page.click("#view-heatmap .state .btn")
    page.wait_for_selector(".tile")
    assert page.locator(".tile").count() == 11


def test_broken_server_is_not_mistaken_for_a_new_user(seeded, open_page):
    page = open_page(seeded.url, errors_ok=True)
    page.wait_for_selector("[data-card=AAPL]")
    page.route("**/api/watchlist", lambda r: r.fulfill(status=500, json={"error": "Database is locked", "code": "server_error"}))
    page.reload()
    page.wait_for_selector(".boot-error >> text=Database is locked")
    assert page.locator(".setup").count() == 0
    page.unroute("**/api/watchlist")
    page.click("text=Try again")
    page.wait_for_selector("[data-card=AAPL]")


def test_login(open_page):
    s = Server("--empty", APP_PASSWORD="ui-test-only")
    try:
        page = open_page(s.url, errors_ok=True)
        page.fill("#login-pw", "wrong")
        page.keyboard.press("Enter")
        page.wait_for_selector("text=Wrong password")
        page.fill("#login-pw", "ui-test-only")
        page.keyboard.press("Enter")
        page.wait_for_selector(".setup")
        page.fill("#ticker-input", "KO")
        page.press("#ticker-input", "Enter")
        page.wait_for_selector(".chip")
        page.reload()
        page.wait_for_selector("[data-card=KO]")
        # A session that ends while the page is open goes back to the login
        page.wait_for_selector("[data-card=KO] .sig")
        page.context.clear_cookies()
        press(page, "refreshNow")
        page.wait_for_selector("#login-pw")
        page.fill("#login-pw", "ui-test-only")
        page.keyboard.press("Enter")
        page.wait_for_selector("[data-card=KO]")
        press(page, "openSettings")
        page.click("[data-click=logout]")
        page.wait_for_selector("#login-pw")
    finally:
        s.stop()


def test_print_shows_only_the_signals(seeded, open_page):
    page = open_page(seeded.url + "/#signals")
    page.wait_for_selector(".article")
    page.emulate_media(media="print")
    for sel in (".mast", ".index", ".rail", ".dock", ".article-body .row"):
        assert page.locator(sel).first.is_hidden(), sel
    assert page.locator(".article").first.is_visible()


def test_reduced_motion(seeded, open_page):
    page = open_page(seeded.url)
    page.emulate_media(reduced_motion="reduce")
    assert page.evaluate("getComputedStyle(document.querySelector('.live') || document.body).transitionDuration") in ("0s", "0s, 0s")


def test_offline_shows_the_last_prices(seeded, open_page):
    page = open_page(seeded.url, sw=True, errors_ok=True)
    page.wait_for_selector("[data-card=AAPL] .live")
    page.evaluate("navigator.serviceWorker.ready.then(() => 1)")
    page.wait_for_timeout(1500)
    page.reload()
    page.wait_for_selector("[data-card=AAPL] .live")
    page.wait_for_timeout(800)
    page.context.set_offline(True)
    page.reload()
    page.wait_for_selector("[data-card=AAPL] .live.stale")
    assert "$190.00" in page.inner_text("[data-card=AAPL]")
    assert "last saved prices" in page.inner_text("#dash-prefix")
    assert page.evaluate("document.fonts.check('16px Besley')")
    page.context.set_offline(False)


class Proxy:
    """Serves the old front end first, then passes everything to the real app. Same address for both, as after an upgrade."""
    def __init__(self, target):
        self.old = True
        me = self

        class H(BaseHTTPRequestHandler):
            def do(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0)) or None
                name = {"/": "index.html"}.get(self.path, self.path.lstrip("/"))
                f = os.path.join(HERE, "old", name)
                if me.old and "/" not in name and os.path.exists(f):
                    kind = {"html": "text/html", "js": "text/javascript", "css": "text/css"}[name.rsplit(".", 1)[1]]
                    self.reply(200, {"Content-Type": kind, "Cache-Control": "no-cache"}, open(f, "rb").read())
                    return
                req = urllib.request.Request(target + self.path, body, {k: v for k, v in self.headers.items() if k.lower() in ("content-type", "accept")}, method=self.command)
                try:
                    r = urllib.request.urlopen(req, timeout=60)
                except urllib.error.HTTPError as e:
                    r = e
                self.reply(r.status, {k: v for k, v in r.headers.items() if k.lower() in ("content-type", "cache-control", "content-security-policy")}, r.read())
            do_GET = do_POST = do_PUT = do_DELETE = do

            def reply(self, code, headers, body):
                self.send_response(code)
                for k, v in {**headers, "Content-Length": str(len(body))}.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://localhost:{self.http.server_port}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()


def test_people_with_the_old_service_worker_get_the_new_version(seeded, open_page):
    """old/sw.js is the real one from version 2: cache first, so it kept showing old code for ever"""
    proxy = Proxy(seeded.url)
    page = open_page(proxy.url, sw=True, wait=False, errors_ok=True)
    page.wait_for_selector("#old")
    page.evaluate("navigator.serviceWorker.ready.then(() => 1)")
    page.wait_for_timeout(500)
    page.reload()
    assert page.evaluate("!!navigator.serviceWorker.controller && caches.has('pg-shell-v1')")
    proxy.old = False
    # Without the fix this one visit, and every later one, shows the old page
    page.goto(proxy.url + "/")
    page.wait_for_selector("[data-card=AAPL] .live", timeout=30000)
    assert page.locator("#old").count() == 0
    keys = page.evaluate("caches.keys()")
    assert "pg-shell-v1" not in keys and "pg-data-v1" not in keys
    page.reload()
    page.wait_for_selector("[data-card=AAPL] .live")
    proxy.http.shutdown()
    assert json.dumps(keys)
