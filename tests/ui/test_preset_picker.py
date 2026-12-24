"""What the page says about the settings in use"""
from conftest import goto, press


def test_notice_follows_the_active_profile(empty, open_page):
    empty.call("POST", "/api/watchlist/import", {"text": "AAPL KO"})
    page = open_page(empty.url)
    goto(page, "signals")
    note = lambda: page.inner_text("#signals-tested")
    assert "default settings" in note() and "0.4% worse to 0.8% better" in note()
    for body, words in (("from-preset/low_vol_income", "1.2% worse to 1.6% better"), (None, "Your own settings have not been tested")):
        empty.call("POST", f"/api/profiles/{body}" if body else "/api/profiles", {"is_active": True} if body else {
            "name": "Mine", "rsi_oversold": 22, "is_active": True})
        page.reload()
        page.wait_for_selector("#signals-tested")
        assert words in note() and "0.8% better" not in note()
    page.click("text=What happened after past scores")
    page.wait_for_selector("text=This table is for the default settings, not for Mine.")


def test_picker_has_a_short_list_and_keeps_research_rules(empty, open_page):
    empty.call("POST", "/api/watchlist/import", {"text": "AAPL"})
    page = open_page(empty.url)
    page.wait_for_selector("[data-card=AAPL]")
    page.wait_for_function("async () => (await import('/js/core/state.js')).S.researchPresets.length")
    press(page, "newProfile")
    page.wait_for_selector("#profile-dialog #pf-preset")
    counts = page.evaluate("[...document.querySelectorAll('#pf-preset optgroup')].map(g => [g.label, g.children.length])")
    assert counts == [["Short list", 10], ["More", 9]]
    names = page.evaluate("[...document.querySelectorAll('#pf-preset option')].map(o => o.value.toLowerCase())")
    assert len(set(names)) == 20
    page.select_option("#pf-preset", "Short-term mean reversion")
    assert "0.5% better" in page.inner_text("#pf-info") and "reliably better" in page.inner_text("#pf-info")
    page.click("#profile-dialog .btn-main")
    page.wait_for_selector("text=Profile saved")
    assert empty.get("/api/profiles")[-1]["preset_key"] == "mean_reversion_rsi2"
    press(page, "styleQuiz")
    for _ in range(5):
        page.locator("#quiz-host .quiz-opt").first.click()
        page.click("#quiz-host .btn-main")
    page.wait_for_selector("#quiz-host .match")
    text = page.inner_text("#quiz-host")
    assert "% match" not in text and "not about better results" in text and text.count("In a test on 435") == 3


def test_averages_say_what_they_are_based_on(seeded, open_page):
    page = open_page(seeded.url)
    page.wait_for_selector("[data-card=AAPL] .live")
    defs = page.evaluate("async () => { const g = await (await fetch('/js/core/glossary.js')).text(); return ['ma20', 'ma50', 'ma200'].map(k => g.split('\\n').find(l => l.trim().startsWith(k + ':'))) }")
    assert all("adjusted for dividends" in d and "other sites" in d for d in defs)
    page.click("[data-card=AAPL] .sym-btn")
    page.wait_for_selector("#chart-holder >> text=adjusted for dividends")
