"""Smoke test the same ZIP that is intended for Vercel Drop."""
import os
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from playwright.sync_api import sync_playwright

with TemporaryDirectory() as folder, ZipFile(".local/webbench.zip") as z:
    z.extractall(folder)
    handler = partial(SimpleHTTPRequestHandler, directory=folder)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server, sync_playwright() as p:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = p.chromium.launch(executable_path=os.getenv("WEBBENCH_BROWSER_EXECUTABLE") or None)
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("response", lambda r: errors.append(r.url) if r.status >= 400 else None)
        page.goto(f"http://127.0.0.1:{server.server_port}")
        page.locator("#summary", has_text="Defuddle").wait_for()
        assert page.get_by_role("link", name="Run Benchmark").get_attribute("href") == "https://webbench-live-preview.onrender.com/"
        page.get_by_text("Explore synthetic benchmark").click()
        page.locator("#policies table").wait_for()
        assert page.locator("dialog").count() == 0
        assert page.get_by_role("link", name="Run Benchmark").get_attribute("href") == "https://webbench-live-preview.onrender.com/"
        page.get_by_text("Evidence", exact=True).click()
        page.locator("#list button").first.click()
        page.locator("#detail", has_text="expected").wait_for()
        page.locator("#run").select_option("fault")
        page.locator("#status", has_text="FAULT INJECTION").wait_for()
        page.get_by_text("Drift", exact=True).click()
        page.locator("#alerts", has_text="fields").wait_for()
        page.get_by_text("Live study", exact=True).click()
        page.locator("#summary", has_text="Defuddle").wait_for()
        assert not errors, errors
        browser.close()
        server.shutdown()
