"""The top of the dashboard, its layouts, and prices that show before everything else is in"""
from conftest import goto

ORDER = "() => [...document.querySelectorAll('#dashboard-content [data-card]')].map(c => c.dataset.card)"
FIRST = {"symbol": "AAPL", "price": 123.45, "change": 1, "pct_change": 0.82, "currency": "USD", "last_trade": "2026-12-22", "age_s": 0}


def hold(page, path, held):
    page.route("**/api/quote/saved", lambda r: r.fulfill(json={}))
    page.route(f"**/api/quote{path}", lambda r: held.append(r))


def test_prices_show_before_the_histories_are_in(seeded, open_page):
    page, held = open_page(seeded.url), []
    page.wait_for_selector("[data-card=AAPL] .live")
    hold(page, "", held)
    page.route("**/api/quote/first", lambda r: r.fulfill(json={"AAPL": FIRST}))
    page.reload()
    page.wait_for_selector("[data-card=AAPL] >> text=$123.45")
    assert "Getting the price" in page.inner_text("[data-card=KO]")
    assert "loading the rest" in page.inner_text("#rail-refresh")
    assert "Your holdings" not in page.inner_text("#look")            # a sum needs whole quotes
    page.evaluate("location.hash = 'portfolio'")
    page.wait_for_selector("#view-portfolio:not([hidden])")
    assert "$123.45" not in page.inner_text("#view-portfolio")
    page.evaluate("location.hash = 'dashboard'")
    held[0].continue_()
    page.wait_for_selector("[data-card=AAPL] >> text=$190.00")
    assert "$123.45" not in page.inner_text("body") and "loading the rest" not in page.inner_text("#rail-refresh")


def test_a_late_first_price_does_not_replace_the_whole_quote(seeded, open_page):
    page, held = open_page(seeded.url), []
    page.wait_for_selector("[data-card=AAPL] .live")
    hold(page, "/first", held)
    page.reload()
    page.wait_for_selector("[data-card=AAPL] >> text=$190.00")
    held[0].fulfill(json={"AAPL": FIRST})
    page.wait_for_timeout(300)
    assert "$190.00" in page.inner_text("[data-card=AAPL]") and "$123.45" not in page.inner_text("body")


def test_what_needs_a_look_gives_reasons(seeded, open_page):
    page = open_page(seeded.url)
    page.wait_for_selector("[data-card=AAPL] .sig")
    look = page.inner_text("#look")
    assert "Your alert: above $100.00" in look and "Biggest move" in look and "Your holdings" in look
    first = page.locator("#look li button").first
    assert first.get_attribute("data-sym") == "AAPL"
    first.click()
    page.wait_for_selector("#chart-modal[open]")


def test_changed_signals_need_an_earlier_day_and_the_same_settings(seeded, open_page):
    page = open_page(seeded.url)
    page.wait_for_selector("[data-card=AAPL] .sig")
    page.wait_for_function("localStorage.pg_signals")
    assert "the rules went" not in page.inner_text("#look").lower()
    flip = """same => { const m = JSON.parse(localStorage.pg_signals); for (const k in m.now) m.now[k] = m.now[k] === 'BUY' ? 'SELL' : 'BUY';
              m.day = '2026-01-05'; if (!same) m.id = 'other'; localStorage.pg_signals = JSON.stringify(m) }"""
    for same in (True, False):
        page.evaluate(flip, same)
        page.reload()
        page.wait_for_selector("[data-card=AAPL] .sig")
        page.wait_for_timeout(200)
        text = page.inner_text("#look").lower()
        assert ("the rules went" in text and "since jan 5" in text) is same


def test_sorting_is_kept(seeded, open_page):
    page = open_page(seeded.url)
    page.wait_for_selector("[data-card=AAPL] .sig")
    mine = page.evaluate(ORDER)
    page.select_option("#sort-pick", "az")
    assert page.evaluate(ORDER) == sorted(mine)
    page.select_option("#sort-pick", "move")
    q = seeded.call("POST", "/api/quote", {"tickers": mine})
    moves = [abs(q[s]["pct_change"]) for s in page.evaluate(ORDER)]
    assert moves == sorted(moves, reverse=True)
    page.reload()
    page.wait_for_selector("[data-card=AAPL] .live")
    assert page.input_value("#sort-pick") == "move"
    page.select_option("#sort-pick", "mine")
    assert page.evaluate(ORDER) == mine


def test_a_phone_has_its_own_layout(seeded, open_page):
    page = open_page(seeded.url, width=390)
    page.wait_for_selector(".line[data-card=AAPL] .sig")
    page.click("#view-pick [data-key=cards]")
    page.wait_for_selector(".slip[data-card=AAPL] .quad")
    assert seeded.get("/api/preferences")["density"] == "compact"
    page.reload()
    page.wait_for_selector(".slip[data-card=AAPL]")
    page.click("#view-pick [data-key=list]")
    # Edit and remove are inside the stock's page there
    page.click("[data-card=KO] button")
    page.wait_for_selector("#chart-modal [data-click=editTicker]")
    page.click("#chart-modal [data-click=chartDrop]")
    page.wait_for_selector("text=KO removed")
    assert page.locator("[data-card=KO]").count() == 0
    page.click("#toasts >> text=Undo")
    page.wait_for_selector("[data-card=KO]")


def test_layout_button_saves_the_choice(seeded, open_page):
    page = open_page(seeded.url)
    page.wait_for_selector("[data-card=AAPL] .live")
    with page.expect_response("**/api/preferences"):
        page.click("#view-pick [data-key=list]")
    page.wait_for_selector("#expanded-table")
    assert seeded.get("/api/preferences")["density"] == "expanded"


def test_signals_start_with_a_count_and_can_be_filtered(seeded, open_page):
    page = open_page(seeded.url)
    goto(page, "signals")
    page.wait_for_selector(".article")
    assert "clues on this chart lean up" in page.locator(".article-body > p").first.inner_text()
    assert page.locator(".article").count() == 5
    b = page.locator("[data-click=signalOnly]").nth(1)
    n = int(b.inner_text().split()[-1])
    b.click()
    assert page.locator(".article").count() == n


def test_chart_reads_out_each_bar(seeded, open_page):
    page = open_page(seeded.url)
    page.wait_for_selector("[data-card=AAPL] .live")
    page.click("[data-card=AAPL] .sym-btn")
    page.wait_for_selector("#plotly-chart .main-svg")
    bars = seeded.get("/api/chart/AAPL?range=1Y")
    out = lambda: page.inner_text("#chart-readout")
    has = lambda key, i: f"${bars[key][i]:,.2f}" in out()
    assert has("close", -1)
    page.focus("#plotly-chart")
    page.keyboard.press("ArrowLeft")
    assert has("close", -2) and has("high", -2) and page.locator(".crosshair").is_visible()
    box = page.locator("#plotly-chart").bounding_box()
    at = page.evaluate("i => { const e = document.getElementById('plotly-chart'), a = e._fullLayout.xaxis; return a._offset + a.d2p(e.data[0].x[i]) }", 60)
    page.mouse.move(box["x"] + at, box["y"] + 120)
    assert has("open", 60) and has("close", 60)
    page.mouse.move(box["x"] + at, box["y"] - 60)
    assert has("close", -1)


def test_a_missing_day_is_said_once(seeded, open_page):
    page = open_page(seeded.url)
    page.wait_for_selector("[data-card=AAPL] .live")
    note = "Yahoo has no prices for December 18, so the averages and signals are missing that day."

    def answer(route):
        r = route.fetch()
        route.fulfill(response=r, json={k: {**v, "note": note} for k, v in r.json().items()})
    page.route("**/api/quote", answer)
    page.click("#refresh-now")
    page.wait_for_selector("#dash-prefix >> text=December 18")
    assert page.inner_text("body").count("December 18") == 1


def test_setup_can_be_skipped_after_the_tickers(empty, open_page):
    page = open_page(empty.url)
    assert page.locator("#ob-skip").is_hidden()
    page.click(".setup [data-sym=AAPL]")
    page.wait_for_selector(".chip")
    page.click("#ob-skip")
    page.wait_for_selector("[data-card=AAPL] .live")
    assert empty.get("/api/profiles") == []
