"""Desktop and mobile smoke test of the private lab. --live makes real HTTP calls."""
import argparse
import os
import secrets
import socket
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

import uvicorn
from playwright.sync_api import sync_playwright

from webbench import live_lab
from webbench.api import app


def fixture(url, provider, budget, timeout):
    return dict(source=url, provider=provider, text="18-Mar-2013 .postN", error=None, ms=10,
                sha256="fixture", retained_bytes=20)


def run(live):
    token = secrets.token_urlsafe(32)
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, WEBBENCH_TOKEN=token,
            WEBBENCH_DB=str(Path(folder)/"test.db"), WEBBENCH_CUSTOM_LIVE="yes", WEBBENCH_LIVE_HOSTS="peps.python.org"):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
        server_thread = threading.Thread(target=server.run, daemon=True)
        server_thread.start()
        deadline = time.monotonic() + 10
        while not server.started and time.monotonic() < deadline:
            time.sleep(.05)
        if not server.started:
            raise RuntimeError("API failed to start")
        stop = threading.Event()

        def worker():
            while not stop.is_set():
                if not live_lab.work():
                    stop.wait(.15)

        worker_thread = threading.Thread(target=worker, daemon=True)
        worker_thread.start()
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(executable_path=os.getenv("WEBBENCH_BROWSER_EXECUTABLE") or None)
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                page.goto(f"http://127.0.0.1:{port}/benchmark.html")
                page.locator("#token").fill(token)
                page.locator("#urls").fill("https://peps.python.org/pep-0440/")
                page.locator("#objective").fill("Retrieve packaging identifiers")
                page.locator("#expected").fill('{"date":"18-Mar-2013","suffix":".postN"}')
                page.locator("#deadline").fill("15000")
                page.locator("#start").click()
                page.locator("#progress", has_text="completed").wait_for(timeout=60000)
                assert page.locator("#summary tr").count() == 2
                assert page.locator("#summary tr", has_text="1/1").count() == 2
                page.locator("#jobs button").first.click()
                page.locator("#evidence", has_text="literal_checks").wait_for()
                with page.expect_download() as download:
                    page.locator("#report-json").click()
                assert download.value.suggested_filename == "webbench-live.json"
                with page.expect_download() as download:
                    page.locator("#report-csv").click()
                assert download.value.suggested_filename == "webbench-live.csv"
                page.locator("#history-button").click()
                page.locator("#history-list button").first.click()
                page.locator("#progress", has_text="completed").wait_for()
                if live:
                    Path(".local").mkdir(exist_ok=True)
                    page.locator("#token").fill("")
                    page.locator("#builder").screenshot(path=".local/custom-builder.png")
                    page.locator("#workspace").screenshot(path=".local/custom-live.png")
                page.set_viewport_size({"width": 390, "height": 844})
                assert page.locator("#builder").is_visible()
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                browser.close()
        finally:
            stop.set()
            worker_thread.join(timeout=20)
            server.should_exit = True
            server_thread.join(timeout=10)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    if args.live:
        run(True)
    else:
        with patch.object(live_lab, "retrieve", side_effect=fixture):
            run(False)
    print("Live lab browser smoke passed" if args.live else "Fixture lab browser smoke passed")
