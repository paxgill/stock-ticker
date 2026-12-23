"""The things people do most, in a real browser against the real app on made-up prices"""
import json
import re

import pytest
from conftest import VIEWS, goto, press, settle


def test_first_run_with_one_ticker(empty, open_page):
    page = open_page(empty.url)
    assert page.locator("#ob-next").is_disabled()
    page.fill("#ticker-input", "aapl")
    page.press("#ticker-input", "Enter")
    page.wait_for_selector(".chip >> text=AAPL")
    page.click("[data-click=obTier]")
    page.wait_for_selector("[data-click=obTier] >> text=Core Hold")
    page.click("#ob-next")
    page.fill("[name=price-AAPL]", "100")
    page.click("#ob-next")
    page.select_option("#pf-preset", "Swing Trader")
    assert page.locator("#pf-ma_weight").is_disabled()
    page.click("[data-click=pfCustom]")
    page.locator("#pf-ma_weight").fill("60")
    weights = page.evaluate("[...document.querySelectorAll('#pf-weights input')].map(e => +e.value)")
    assert weights[0] == 60 and sum(weights) == 100
    page.click("#ob-next")
    page.click("label:has([value='900'])")
    page.click("#ob-next")
    page.click("label:has([value=expanded])")
    page.click("#ob-next")
    page.wait_for_selector("#expanded-table .live")
    assert "$190.00" in page.inner_text("#expanded-table")
    p = empty.get("/api/preferences")
    assert (p["interval"], p["density"]) == ("900", "expanded")
    assert [x["is_active"] for x in empty.get("/api/profiles")] == [True]
    w = empty.get("/api/watchlist")[0]
    assert (w["tier"], w["alert_price"]) == ("Core Hold", 100)


def test_old_browser_data_moves_into_the_database(empty, open_page):
    old = {"tickers": [{"symbol": "AAPL", "name": "Apple"}, {"symbol": "KO"}], "alerts": {"KO": {"direction": "below", "price": 50}}, "interval": 900, "density": "expanded"}
    page = open_page(empty.url, storage={"terminal_state": json.dumps(old)}, theme="light")
    page.wait_for_selector("#expanded-table")
    assert page.evaluate("localStorage.terminal_state") is None
    assert page.evaluate("document.documentElement.dataset.theme") == "light"
    w = {t["symbol"]: t for t in empty.get("/api/watchlist")}
    assert set(w) == {"AAPL", "KO"} and w["KO"]["alert_price"] == 50
    assert empty.get("/api/preferences")["interval"] == "900"


def test_dashboard_card_tags_and_undo(seeded, open_page):
    page = open_page(seeded.url)
    page.wait_for_selector("[data-card=AAPL] .live")
    page.click(".strip [data-tag=\"dad's pick\"]")
    assert page.locator("[data-card]").count() == 1
    page.click("text=Show all")
    page.wait_for_selector("[data-card=AAPL] .sig")
    page.click("[data-card=AAPL] [data-click=dropTicker]")
    page.wait_for_selector("[data-card=AAPL]", state="detached")
    page.click("#toasts >> text=Undo")
    page.wait_for_selector("[data-card=AAPL]")
    assert next(t for t in seeded.get("/api/watchlist") if t["symbol"] == "AAPL")["tags"] == ["core", "dad's pick"]


def test_shortcuts(seeded, open_page):
    page = open_page(seeded.url)
    page.wait_for_selector("[data-card=AAPL] .live")
    for i, v in enumerate(VIEWS, 1):
        page.keyboard.press(str(i))
        page.wait_for_selector(f"#view-{v}:not([hidden])")
    settle(page)
    page.keyboard.press("t")
    assert page.evaluate("[document.documentElement.dataset.theme, localStorage.pg_theme]") == ["light", "light"]
    page.keyboard.press("a")
    page.wait_for_timeout(300)
    assert page.evaluate("document.activeElement.id") == "dash-ticker-input"
    page.keyboard.type("t2")
    assert page.locator("#view-dashboard").is_visible(), "keys typed into a box must not change the page"
    page.locator("#main").focus()
    page.keyboard.press("?")
    page.wait_for_selector("#shortcuts-modal[open]")
    page.keyboard.press("3")
    assert page.locator("#view-dashboard").is_visible(), "shortcuts are off while a dialog is open"
    page.keyboard.press("Escape")
    page.wait_for_selector("#shortcuts-modal", state="detached")


def test_palette_finds_and_adds(seeded, open_page):
    page = open_page(seeded.url)
    page.wait_for_selector("[data-card=AAPL]")
    page.keyboard.press("/")
    page.fill("#palette-in", "journ")
    page.keyboard.press("Enter")
    page.wait_for_selector("#view-journal:not([hidden])")
    page.keyboard.press("Control+k")
    page.fill("#palette-in", "jpm")
    page.click("text=Add JPM to the watchlist")
    page.wait_for_selector("#toasts >> text=JPM added")
    assert "JPM" in [t["symbol"] for t in seeded.get("/api/watchlist")]


def test_enter_on_cancel_does_not_delete(seeded, open_page):
    page = open_page(seeded.url + "/#journal")
    settle(page)
    page.locator("[data-click=deleteTrade]").first.click()
    page.wait_for_selector("#confirm-dialog[open]")
    assert page.evaluate("document.activeElement.id") == "confirm-cancel"
    page.keyboard.press("Enter")
    page.wait_for_selector("#confirm-dialog", state="detached")
    assert len(seeded.get("/api/trades")) == 3
    page.locator("[data-click=deleteTrade]").first.click()
    page.keyboard.press("Escape")
    page.wait_for_selector("#confirm-dialog", state="detached")
    assert len(seeded.get("/api/trades")) == 3
    page.locator("[data-click=deleteTrade]").first.click()
    page.keyboard.press("Tab")
    assert page.evaluate("document.activeElement.id") == "confirm-ok"
    page.keyboard.press("Enter")
    page.wait_for_selector("#toasts >> text=Trade deleted")
    assert len(seeded.get("/api/trades")) == 2


def test_reset_clears_everything(seeded, open_page):
    seeded.call("PUT", "/api/preferences", {"density": "expanded"})
    page = open_page(seeded.url)
    page.wait_for_selector("#expanded-table")
    press(page, "openSettings", tab="data")
    page.click("[data-click=resetAll]")
    page.click("#confirm-ok")
    page.wait_for_selector(".setup")
    for path in ("watchlist", "portfolio", "trades", "profiles"):
        assert seeded.get(f"/api/{path}") == [], path
    assert seeded.get("/api/preferences")["density"] == "compact"


def test_position_and_money_format(seeded, open_page):
    page = open_page(seeded.url + "/#portfolio")
    settle(page)
    page.wait_for_selector("#portfolio-risk .verdict")
    text = page.inner_text("#view-portfolio")
    assert "\u2212$120.00" in text and "$-" not in text
    page.click("[data-click=addPosition]")
    page.fill("#pos-symbol", "msft")
    page.fill("#pos-shares", "2.5")
    page.fill("#pos-cost", "400")
    page.click("text=Save position")
    page.wait_for_selector(".portfolio-table >> text=MSFT")
    pos = next(p for p in seeded.get("/api/portfolio") if p["symbol"] == "MSFT")
    page.click(f"[data-click=editPosition][data-id='{pos['id']}']")
    page.fill("#pos-notes", "hi")
    page.click("text=Save position")
    page.wait_for_selector(".portfolio-table >> text=hi")
    with page.expect_download() as d:
        page.click("text=Export CSV")
    assert d.value.suggested_filename == "portfolio.csv"


def test_trade_profit_is_never_carried_onto_a_buy(seeded, open_page):
    page = open_page(seeded.url + "/#journal")
    settle(page)
    page.click("[data-click=logTrade]")
    page.fill("#trade-symbol", "aapl")
    page.fill("#trade-shares", "1")
    page.fill("#trade-price", "180")
    page.click(".pill:has([value=Sell])")
    page.wait_for_timeout(700)
    assert page.input_value("#trade-pnl") == "30"
    page.click(".pill:has([value=Buy])")
    assert page.locator("#pnl-field").is_hidden()
    page.click("#trade-dialog .btn-main")
    page.wait_for_selector("#toasts >> text=Trade logged")
    assert seeded.get("/api/trades?action=Buy")[0]["realized_pnl"] is None
    page.click("[data-click=logTrade]")
    page.click(".pill:has([value=Sell])")
    page.fill("#trade-symbol", "aapl")
    page.fill("#trade-shares", "1")
    page.fill("#trade-price", "150")
    page.fill("#trade-pnl", "0")
    page.click("#trade-dialog .btn-main")
    page.wait_for_selector("#trade-dialog", state="detached")
    assert 0 in [t["realized_pnl"] for t in seeded.get("/api/trades?action=Sell")]


def test_signal_to_size_to_trade(seeded, open_page):
    page = open_page(seeded.url + "/#signals")
    page.wait_for_selector(".article")
    page.locator("[data-click=signalDetail].btn").first.click()
    page.wait_for_selector("#signal-detail .fam")
    page.keyboard.press("Escape")
    page.locator("[data-click=sizeSignal]").first.click()
    page.fill("#sz-equity", "50000")
    page.wait_for_selector("#sizing-shares")
    page.wait_for_timeout(600)
    shares = int(re.sub(r"\D", "", page.inner_text("#sizing-shares").split(" ")[0]))
    assert shares > 0
    page.click("[data-click=sizingLog]")
    assert page.input_value("#trade-shares") == str(shares)
    page.click("#trade-dialog [data-click=closeDialog].btn")
    page.keyboard.press("Escape")
    art = page.locator(".article").first
    sig = art.locator(".sig").inner_text()
    art.locator("[data-click=logSignal]").click()
    page.fill("#trade-shares", "1")
    page.click("#trade-dialog .btn-main")
    page.wait_for_selector("#trade-dialog", state="detached")
    t = next(t for t in seeded.get("/api/trades") if t["signal_triggered"])
    assert t["signal_type"].lower() in sig.lower() and t["signal_confidence"] is not None


def test_backtest(seeded, open_page):
    page = open_page(seeded.url + "/#backtest")
    page.click("#bt-run")
    page.wait_for_selector("#bt-equity-chart .main-svg")
    page.wait_for_selector("#bt-dd-chart .main-svg")
    text = page.inner_text("#bt-result")
    for word in ("How sure can you be", "Sharpe ratio", "Sortino", "Calmar", "Worst drawdown"):
        assert word in text, word
    assert page.locator("#bt-result .range").count() == 2
    page.click("[data-click=btMode][data-key=basket]")
    page.fill("#bk-k", "2")
    page.click("#bk-run")
    page.wait_for_selector("#bk-chart .main-svg", timeout=60000)
    assert "What it held" in page.inner_text("#bk-result")


def test_backtest_with_no_losing_trades(seeded, open_page):
    page = open_page(seeded.url + "/#backtest")

    def all_winners(route):
        r = route.fetch()
        d = r.json()
        d["stats"].update(profit_factor=None, profit_factor_infinite=True, hit_rate=100)
        route.fulfill(response=r, json=d)
    page.route("**/api/backtest", all_winners)
    page.click("#bt-run")
    page.wait_for_selector("text=No losses")


def test_scoreboard_and_time_machine(seeded, open_page):
    page = open_page(seeded.url + "/#scoreboard")
    page.click("#sb-backfill-btn")
    page.wait_for_selector(".sb-table", timeout=90000)
    assert page.locator("#view-scoreboard .range").count() == 1
    page.click("[data-click=sbHorizon][data-key='5']")
    page.wait_for_selector("text=Average 1 week return")
    page.locator("[data-click=history]").first.click()
    page.wait_for_selector("#tm-result >> text=What happened next")
    page.click("[data-click=tmGo] >> text=3m ago")
    settle(page)
    assert "What happened next" in page.inner_text("#tm-result")


def test_options_ideas(seeded, open_page):
    page = open_page(seeded.url + "/#optsig")
    page.click(".strat[data-id=iron_condor]")
    page.wait_for_selector(".idea .payoff", state="attached", timeout=60000)
    page.click("#os-params summary")
    sent = []
    page.on("request", lambda r: sent.append(r.url) if "/signals/" in r.url else None)
    page.fill("#os-ivr_max", "70")
    page.fill("#os-ivr_max", "100")
    page.fill("#os-dte", "60")
    page.fill("#os-take_profit", "35")
    page.click("#os-params .btn-main")
    settle(page)
    assert all(x in sent[-1] for x in ("ivr_max=100", "dte_min=", "dte_max=", "take_profit=35")), sent
    assert "35%" in page.inner_text(".idea >> nth=0")
    slider = page.locator(".idea .payoff input").first
    before = page.locator(".payoff-read").first.inner_text()
    slider.focus()
    page.keyboard.press("Home")
    assert page.locator(".payoff-read").first.inner_text() != before
    page.click("text=Change strategy")
    assert page.locator(".strat").count() == 15


def test_options_quiz_start_over_brings_the_list_back(seeded, open_page):
    page = open_page(seeded.url + "/#optsig")
    page.click("[data-click=osQuiz]")
    for i in range(7):
        page.wait_for_selector(f"text=Question {i + 1} of 7")
        page.keyboard.press("Space")
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Enter")
    page.wait_for_selector("#optsig-matches")
    assert page.locator(".match").count() == 5
    page.click("[data-click=osStartOver]")
    assert page.locator(".strat").count() == 15


def test_quiz_does_not_steal_keys_afterwards(seeded, open_page):
    page = open_page(seeded.url)
    page.wait_for_selector("[data-card=AAPL]")
    page.click("[data-card=AAPL] .sym-btn")
    page.click("#ct-tab-options")
    page.click("[data-click=optSub][data-key=quiz]")
    page.wait_for_selector("text=Question 1 of 7")
    page.keyboard.press("Escape")
    page.wait_for_selector("#chart-modal", state="detached")
    page.fill("#dash-ticker-input", "ABC")
    page.keyboard.press("ArrowLeft")
    page.keyboard.type("x")
    assert page.input_value("#dash-ticker-input") == "ABxC"


@pytest.mark.parametrize("width", [390, 1280])
def test_chart_dialog(seeded, open_page, width):
    page = open_page(seeded.url, width=width)
    page.wait_for_selector("[data-card=AAPL] .live")
    # A phone shows a list, where the whole line opens the chart
    opener = page.locator("[data-card=AAPL] [data-click=chart]" + ("" if width < 500 else ".btn-icon"))
    opener.click()
    page.wait_for_selector("#plotly-chart .main-svg")
    if width < 500:
        box = page.locator("#chart-modal").bounding_box()
        assert (box["x"], box["y"], box["width"], box["height"]) == (0, 0, 390, 844)
        assert page.locator("#plotly-chart").bounding_box()["width"] > 330
    traces = lambda: page.evaluate("document.getElementById('plotly-chart').data.length")
    n = traces()
    page.uncheck("#ma200-toggle")
    page.wait_for_timeout(200)
    assert traces() == n - 1
    page.click("[data-click=chartRange][data-key='1M']")
    settle(page)
    page.wait_for_selector("#plotly-chart .main-svg")
    page.click("#ct-tab-company")
    page.wait_for_selector(".qbars")
    page.click("#ct-tab-options")
    page.wait_for_selector(".chain tbody tr")
    page.click("[data-click=optSort][data-col=volume]")
    assert page.locator(".chain [aria-sort=descending]").count() == 1
    page.click("#ct-tab-moves")
    page.wait_for_selector("#mv-body tbody tr")
    # Tab stays inside the dialog
    for _ in range(40):
        page.keyboard.press("Tab")
        assert page.evaluate("document.activeElement === document.body || !!document.activeElement.closest('#chart-modal')")
    page.keyboard.press("Escape")
    page.wait_for_selector("#chart-modal", state="detached")
    assert page.evaluate("document.activeElement.dataset.click + document.activeElement.dataset.sym") == "chartAAPL"


def test_bell_clears_after_opening(seeded, open_page):
    seeded.call("POST", "/api/alerts/check")
    page = open_page(seeded.url)
    page.wait_for_selector("#alert-badge")
    page.click("#notif-btn")
    page.wait_for_selector("#alerts-dialog >> text=AAPL")
    page.wait_for_selector("#alert-badge", state="detached")
    assert seeded.get("/api/alerts/events") == []


def test_backup_and_restore(seeded, open_page, tmp_path):
    page = open_page(seeded.url)
    page.wait_for_selector("[data-card=AAPL]")
    press(page, "openSettings", tab="data")
    with page.expect_download() as d:
        page.click("[data-click=backup]")
    f = tmp_path / "b.json"
    d.value.save_as(f)
    page.set_input_files("#restore-input", f)
    page.wait_for_selector("text=5 tickers, 3 positions, 3 trades, 1 profiles")
    page.click("#restore-info .btn-main")
    page.wait_for_selector("#toasts >> text=Restored")
    assert [len(seeded.get(f"/api/{k}")) for k in ("watchlist", "portfolio", "trades", "profiles")] == [5, 3, 3, 1]
    page.wait_for_timeout(1500)
    page.wait_for_selector("[data-card=AAPL]")
    seeded.call("POST", "/api/watchlist", {"symbol": "F"})
    press(page, "openSettings", tab="data")
    page.set_input_files("#restore-input", f)
    page.click("label:has([value=replace])")
    page.click("#restore-info .btn-main")
    page.click("#confirm-ok")
    page.wait_for_selector("#toasts >> text=Restored")
    assert "F" not in [t["symbol"] for t in seeded.get("/api/watchlist")]


def test_settings_profiles_and_webhook(seeded, open_page):
    page = open_page(seeded.url, errors_ok=True)
    page.wait_for_selector("[data-card=AAPL]")
    press(page, "openSettings", tab="alerts")
    page.fill("#set-webhook", "http://127.0.0.1/x")
    page.click("text=Save address")
    page.wait_for_timeout(500)
    assert page.inner_text("#webhook-msg") not in ("", "Saved.")
    row = page.locator("[data-row=KO]")
    row.locator("select").select_option("below")
    row.locator("input").fill("60")
    row.locator("input").blur()
    page.wait_for_selector("text=Saved: KO below 60")
    page.click("#set-tab-profiles")
    page.locator("[data-click=usePreset]").first.click()
    page.click("#confirm-ok")
    page.wait_for_selector("#toasts >> text=is now active")
    assert sum(p["is_active"] for p in seeded.get("/api/profiles")) == 1
    page.click("[data-click=newProfile]")
    page.fill("#pf-name", "Second")
    page.click("text=Save profile")
    page.wait_for_selector("#settings-dialog >> text=Second")


def test_import_and_compare(seeded, open_page):
    page = open_page(seeded.url)
    page.wait_for_selector("[data-card=AAPL]")
    page.click("text=Import list")
    page.fill("#csv-import-text", "JPM, AAPL\nZZZZ")
    page.click("#import-dialog .btn-main")
    page.wait_for_selector("#csv-import-result >> text=already on the list")
    page.click("#import-dialog .dlg-foot [data-click=closeDialog]")
    page.locator(".toolbar [data-click=openCompare]").click()
    page.wait_for_selector("#compare-chart .main-svg")
    page.click(".picker .pill:has([value=NVDA])")
    page.wait_for_timeout(800)
    assert page.evaluate("document.getElementById('compare-chart').data.length") == 3


def test_electron_buttons(seeded, open_page):
    api = "window.calls=[];window.electronAPI=Object.fromEntries(['setCompactMode','setFullMode','sendQuotes'].map(k=>[k,()=>calls.push(k)]));electronAPI.toggleAlwaysOnTop=async()=>true;electronAPI.isAlwaysOnTop=async()=>false;"
    page = open_page(seeded.url, init=api)
    page.wait_for_selector("[data-card=AAPL] .live")
    page.click("[data-click=eCompact]")
    page.click("[data-click=eFull]")
    page.click("#aot-btn")
    page.wait_for_selector("#aot-btn[aria-pressed=true]")
    assert page.evaluate("calls") == ["sendQuotes", "setCompactMode", "setFullMode"]


def test_claude_features_when_a_key_is_set(seeded, open_page):
    """No key in tests, so the answers are made up. The shapes are the ones in pgstock/routes/ai.py"""
    seeded.call("POST", "/api/scoreboard/backfill", {"lookback_days": 180})
    text = "First part.\n\nSecond <b>part</b>."
    page = open_page(seeded.url, wait=False)
    asked = []

    def ai(route):
        path = route.request.url.split("/api/ai/")[1].split("?")[0]
        asked.append(path.split("/")[0] + ("!" if "force=1" in route.request.url or '"force":true' in (route.request.post_data or "").replace(" ", "") else ""))
        route.fulfill(json={"status": {"enabled": True}, "briefing": {"enabled": True, "summary": text},
                            "journal-review": {"enabled": True, "result": {"observations": ["You sell early"], "disclaimer": "d"}},
                            "watchlist-query": {"enabled": True, "result": {"matches": [{"symbol": "KO", "reason": "calm"}], "disclaimer": "d"}},
                            }.get(path.split("/")[0], {"enabled": True, "explanation": text}))
    page.route("**/api/ai/**", ai)
    page.reload()
    page.wait_for_selector("#brief-body >> text=Second <b>part</b>.")
    page.click("[data-click=briefAgain]")
    page.fill("#ai-query-input", "calm ones")
    page.keyboard.press("Enter")
    page.wait_for_selector("#ai-query-result >> text=calm")
    goto(page, "signals")
    page.locator("[data-click=signalDetail].btn").first.click()
    page.wait_for_selector("#sd-ai >> text=First part.")
    page.click("[data-click=signalAgain]")
    page.keyboard.press("Escape")
    goto(page, "journal")
    page.click("#journal-ai-btn")
    page.wait_for_selector("text=You sell early")
    goto(page, "backtest")
    page.click("#bt-run")
    page.click("[data-click=btExplain]")
    page.wait_for_selector("#bt-postmortem >> text=First part.")
    goto(page, "scoreboard")
    page.click("[data-click=sbExplain]")
    page.wait_for_selector("#sb-postmortem >> text=First part.")
    page.locator("[data-click=history]").first.click()
    page.click("[data-click=tmExplain]")
    page.wait_for_selector("#tm-explain >> text=First part.")
    assert {"briefing!", "signal-explanation!", "journal-review", "backtest-postmortem", "scoreboard-postmortem", "timemachine-explain"} <= set(asked)


def test_phone_widget_script(seeded, open_page):
    page = open_page(seeded.url)
    page.wait_for_selector("[data-card=AAPL]")
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    press(page, "openWidget")
    page.click("[data-click=copyScript]")
    page.wait_for_selector("#toasts >> text=Script copied")
    code = page.evaluate("navigator.clipboard.readText()")
    assert seeded.url in code and '"AAPL"' in code
    page.click("#wg-tab-setup")
    page.wait_for_selector("text=Install Scriptable")
