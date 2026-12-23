from conftest import goto


def test_signals_page_says_there_is_no_edge_and_shows_the_table(seeded, open_page):
    page = open_page(seeded.url)
    goto(page, "signals")
    assert "no measurable edge" in page.inner_text("body")
    page.click("text=What happened after past scores")
    page.wait_for_selector("#signals-evidence tbody tr")
    assert page.locator("#signals-evidence tbody tr").count() == 7
