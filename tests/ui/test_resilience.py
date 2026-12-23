"""Things that go wrong in real use: races, double clicks, redraws, small windows, holidays"""
import pytest
from conftest import VIEWS, goto, press, settle
from test_states import OVERFLOW


def test_ticker_added_during_a_refresh_gets_a_price(seeded, open_page):
    page = open_page(seeded.url)
    page.wait_for_selector("[data-card=AAPL] .live")
    page.wait_for_timeout(1000)
    held = []
    page.route("**/api/quote", lambda r: held.append(r))
    page.click("#refresh-now")
    page.fill("#dash-ticker-input", "META")
    page.keyboard.press("Enter")
    page.wait_for_selector("[data-card=META]")
    page.wait_for_timeout(200)
    held[0].continue_()
    page.wait_for_timeout(500)
    assert len(held) == 2, "the refresh has to go round again for the new ticker"
    held[1].continue_()
    page.wait_for_selector("[data-card=META] .live")


def test_double_click_does_not_close_what_it_opened(seeded, open_page):
    page = open_page(seeded.url, width=1700)
    page.wait_for_selector("[data-card=NVDA] .sig")
    page.wait_for_timeout(300)
    buttons = page.locator("[data-card] [data-click=chart].btn-icon")
    last = max(range(buttons.count()), key=lambda i: buttons.nth(i).bounding_box()["x"])
    buttons.nth(last).dblclick()
    page.wait_for_timeout(500)
    assert page.locator("#chart-modal").count() == 1
    page.mouse.click(20, 400)
    page.wait_for_selector("#chart-modal", state="detached")


def test_back_closes_a_dialog_and_stays_on_the_page(seeded, open_page):
    page = open_page(seeded.url)
    goto(page, "signals")
    press(page, "openSettings")
    page.go_back()
    page.wait_for_selector("dialog[open]", state="detached")
    assert page.is_visible("#view-signals")
    page.go_back()
    page.wait_for_selector("#view-dashboard:not([hidden])")


def test_focus_survives_a_redraw(seeded, open_page):
    page = open_page(seeded.url)
    page.wait_for_selector("[data-card=NVDA] .sig")
    where = "document.activeElement.dataset.click + document.activeElement.dataset.sym"
    redraw = "import('/js/core/state.js').then(s => s.emit('quotes'))"
    page.focus("[data-card=NVDA] [data-click=editTicker]")
    page.evaluate(redraw)
    assert page.evaluate(where) == "editTickerNVDA"
    page.keyboard.press("Enter")
    page.wait_for_selector("#ticker-dialog")
    page.evaluate(redraw)
    page.keyboard.press("Escape")
    page.wait_for_selector("#ticker-dialog", state="detached")
    assert page.evaluate(where) == "editTickerNVDA"


def test_charts_are_let_go(seeded, open_page):
    page = open_page(seeded.url)
    page.wait_for_selector("[data-card=AAPL] .live")
    cdp = page.context.new_cdp_session(page)
    cdp.send("Performance.enable")

    def listeners():
        cdp.send("HeapProfiler.collectGarbage")
        return {m["name"]: m["value"] for m in cdp.send("Performance.getMetrics")["metrics"]}["JSEventListeners"]

    # Fixed waits, because Playwright keeps every element it waited for alive
    def rounds(n):
        for _ in range(n):
            press(page, "openCompare")
            page.wait_for_timeout(700)
            page.evaluate("document.querySelector('dialog').close()")
            page.wait_for_timeout(100)
    rounds(2)
    before = listeners()
    rounds(5)
    assert listeners() - before < 60


def test_options_ideas_follow_the_watchlist(seeded, open_page):
    page = open_page(seeded.url)
    goto(page, "optsig")
    page.click(".strat >> nth=0")
    settle(page)
    assert page.locator("[data-idea=F]").count() == 0
    goto(page, "dashboard")
    page.fill("#dash-ticker-input", "F")
    page.keyboard.press("Enter")
    page.wait_for_selector("[data-card=F]")
    goto(page, "optsig")
    assert page.locator("[data-idea=F]").count() == 1


def test_size_for_a_short_reads_right(seeded, open_page):
    page = open_page(seeded.url)
    press(page, "openSizing")
    page.fill("#sz-entry", "100")
    page.fill("#sz-stop", "105")
    page.wait_for_selector("#sizing-result >> text=rises to $105.00")
    page.fill("#sz-stop", "95")
    page.wait_for_selector("#sizing-result >> text=falls to $95.00")


def test_penny_stock_price(seeded, open_page):
    page = open_page(seeded.url)
    page.wait_for_selector("[data-card=AAPL] .live")
    page.evaluate("import('/js/core/state.js').then(s => { s.S.quotes.AAPL.price = 0.1234; s.emit('quotes') })")
    assert "$0.1234" in page.inner_text("[data-card=AAPL]")


@pytest.mark.parametrize("when, label", [
    ("2026-12-25T16:00:00Z", "Market closed"), ("2026-12-24T17:00:00Z", "Market open until 1 PM"), ("2026-12-24T19:00:00Z", "After hours"),
    ("2027-03-26T15:00:00Z", "Market closed"), ("2026-12-22T16:00:00Z", "Market open"), ("2026-12-20T16:00:00Z", "Market closed"),
])
def test_market_session_knows_holidays(seeded, open_page, when, label):
    page = open_page(seeded.url)
    page.clock.set_fixed_time(when)
    page.reload()
    page.wait_for_selector("#rail-session")
    assert page.inner_text("#rail-session") == label


def test_compact_window_fits(seeded, open_page):
    """320 px: the desktop app's compact mode, and 400% zoom"""
    page = open_page(seeded.url)
    page.wait_for_selector("[data-card=AAPL] .live")
    page.set_viewport_size({"width": 320, "height": 800})
    for v in VIEWS:
        goto(page, v)
        assert page.evaluate(OVERFLOW) == [], v


def test_week_chart_puts_hours_side_by_side(seeded, open_page):
    page = open_page(seeded.url)
    press(page, "chart", sym="AAPL")
    page.wait_for_selector("#plotly-chart .main-svg")
    page.click("[data-click=chartRange][data-key='1W']")
    settle(page)
    page.wait_for_timeout(500)
    axis = page.evaluate("(({type, ticktext}) => ({type, ticktext}))(document.getElementById('plotly-chart').layout.xaxis)")
    assert axis["type"] == "category" and 3 <= len(axis["ticktext"]) <= 6


def test_missing_option_prices_are_admitted(seeded, open_page):
    page = open_page(seeded.url)

    def no_prices(route):
        r = route.fetch()
        d = r.json()
        for x in d if isinstance(d, list) else d["results"]:
            x.update(current_iv=None, ivr=None, suggested_trade=None, plain_english_plan=None)
        route.fulfill(response=r, json=d)
    page.route("**/api/options/signals/recommend/**", no_prices)
    goto(page, "optsig")
    page.click(".strat >> nth=0")
    page.wait_for_selector("#optsig-cards >> text=No option prices came back")


@pytest.mark.parametrize("tab, proof", [("quiz", "text=Question 1 of 7"), ("guide", ".os details")])
def test_late_option_prices_do_not_cover_another_tab(seeded, open_page, tab, proof):
    page = open_page(seeded.url)
    page.wait_for_selector("[data-card=AAPL] .live")
    held = []
    page.route("**/api/options/expirations/**", lambda r: held.append(r))
    press(page, "chart", sym="AAPL")
    page.click("#ct-tab-options")
    page.click(f"[data-click=optSub][data-key={tab}]")
    page.wait_for_selector(proof)
    held[0].continue_()
    page.wait_for_timeout(1500)
    assert page.locator(proof).count(), "the option prices replaced what the user was looking at"
