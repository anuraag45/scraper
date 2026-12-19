"""Run with a populated demo on loopback. No browser traffic to external sites."""
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1320, "height": 940})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/*", lambda r: r.continue_() if r.request.url.startswith("http://127.0.0.1:8000/")
               else r.abort())
    page.goto("http://127.0.0.1:8000")
    page.locator("#policies table").wait_for()
    page.screenshot(path=".local/dashboard.png")
    page.get_by_text("By task", exact=True).click()
    assert page.locator("#summary tbody tr").count() == 12
    page.get_by_text("Evidence", exact=True).click()
    page.locator("#list button").first.click()
    page.locator("#detail", has_text="expected").wait_for()
    page.set_viewport_size({"width": 390, "height": 844})
    for name in ("Routing", "Drift", "Method", "By task", "Evidence"):
        page.get_by_text(name, exact=True).click()
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), name
    assert not errors, errors
    browser.close()
    print("Dashboard checks passed")
