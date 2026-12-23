"""Things that go wrong in real use: races, double clicks, redraws, small windows, holidays"""
import pytest
from conftest import VIEWS, Server, goto, press, settle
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


def test_saved_prices_show_at_once_with_their_age(seeded, open_page):
    page = open_page(seeded.url)
    page.wait_for_selector("[data-card=AAPL] .live")
    held = []

    def old(route):
        r = route.fetch()
        route.fulfill(response=r, json={s: {**q, "age_s": 3 * 3600, "price": 123.45} for s, q in r.json().items()})
    page.route("**/api/quote/saved", old)
    page.route("**/api/quote", lambda r: held.append(r))
    page.reload()
    page.wait_for_selector("[data-card=AAPL] .live >> text=$123.45")
    assert page.inner_text("#rail-refresh") == "Prices 3h ago, updating"
    assert page.evaluate("document.documentElement.dataset.fresh") == "stale"          # grey, like any old price
    assert page.locator(".notice >> text=alert").count() == 0
    held[0].continue_()
    page.wait_for_selector("[data-card=AAPL] .live >> text=$190.00")
    assert "updating" not in page.inner_text("#rail-refresh")
    assert page.evaluate("document.documentElement.dataset.fresh") != "stale"


def test_prices_that_cannot_be_updated_say_so(seeded, open_page):
    page = open_page(seeded.url, errors_ok=True)
    page.wait_for_selector("[data-card=AAPL] .live")
    page.route("**/api/quote", lambda r: r.abort())
    page.reload()
    page.wait_for_selector("#dash-prefix .notice >> text=Could not refresh")
    assert page.locator("[data-card=AAPL] .live").count() == 1 and "updating" not in page.inner_text("#rail-refresh")


def test_only_changed_cards_are_redrawn(seeded, open_page):
    page = open_page(seeded.url)
    page.wait_for_selector("[data-card=KO] .sig")
    page.wait_for_timeout(800)
    cards = page.evaluate("""async () => { const s = await import('/js/core/state.js');
        const before = Object.fromEntries([...document.querySelectorAll('[data-card]')].map((c) => [c.dataset.card, c]));
        document.querySelector('[data-card=KO] [data-click=editTicker]').focus();
        s.S.quotes.KO.price += 1; s.emit('quotes');
        const kept = [...document.querySelectorAll('[data-card]')].filter((c) => before[c.dataset.card] === c).map((c) => c.dataset.card);
        return { kept, focus: document.activeElement.dataset.click + document.activeElement.dataset.sym }; }""")
    assert "KO" not in cards["kept"] and len(cards["kept"]) == 4 and cards["focus"] == "editTickerKO"
    page.evaluate("import('/js/core/state.js').then((s) => { s.S.watchlist.reverse(); s.emit('quotes') })")
    assert page.eval_on_selector_all("[data-card]", "a => a.map((c) => c.dataset.card)") == ["KO", "TSLA", "NVDA", "MSFT", "AAPL"]


def test_a_click_before_its_code_has_loaded_still_works(seeded, open_page):
    held = []
    page = open_page(seeded.url)
    page.wait_for_selector("[data-card=AAPL] .live")
    page.route("**/js/rest.js*", lambda r: held.append(r))
    page.reload()
    page.wait_for_selector("[data-card=AAPL] .live")
    page.click("[data-click=openSettings]")
    page.click("a[data-tab=heatmap]")
    page.wait_for_selector("#view-heatmap .state-loading")
    held[0].continue_()
    page.wait_for_selector("#settings-dialog[open]")
    page.wait_for_selector(".tile")


def test_strategy_lists_load_after_signing_in(open_page):
    # The code for the other pages now loads on the login page, where the lists it needs are still locked
    s = Server("--empty", APP_PASSWORD="ui-test-only")
    try:
        page = open_page(s.url, errors_ok=True)
        page.fill("#login-pw", "ui-test-only")
        page.keyboard.press("Enter")
        page.wait_for_selector(".setup")
        page.wait_for_function("async () => { const s = await import('/js/core/state.js'); return s.S.strategyPresets.length && s.S.researchPresets.length }")
    finally:
        s.stop()


def test_a_file_from_the_old_version_is_not_kept_under_the_new_address(open_page):
    """In the middle of an update a new page can get an old file. The worker kept that one for good."""
    s = Server()
    try:
        page = open_page(s.url, sw=True)
        page.evaluate("navigator.serviceWorker.controller || new Promise((ok) => navigator.serviceWorker.addEventListener('controllerchange', ok))")
        page.wait_for_timeout(500)
        got = page.evaluate("""async () => {
            const r = await fetch('/js/refresh.js?v=000000000000'); await r.text();
            await new Promise((ok) => setTimeout(ok, 500));
            const c = await caches.open((await caches.keys()).find((k) => k.startsWith('pg-shell')));
            const all = (await c.keys()).map((k) => k.url).filter((u) => u.includes('/js/refresh.js'));
            return [r.ok, all.length, all.some((u) => u.includes('000000000000'))];
        }""")
        assert got == [True, 1, False]
    finally:
        s.stop()


def test_a_server_that_hangs_is_reported(seeded, open_page):
    """The page asks for some things before its code has loaded, and those had no time limit"""
    page = open_page(seeded.url)
    page.wait_for_selector("[data-card=AAPL] .live")
    code = page.evaluate("""async () => {
        const { api } = await import('/js/core/api.js');
        window.early = { '/api/session': new Promise(() => {}) };
        return Promise.race([api.get('/api/session', { timeout: 300 }).then(() => 'answered', (e) => e.code), new Promise((ok) => setTimeout(ok, 3000, 'hung'))]);
    }""")
    assert code == "timeout"
