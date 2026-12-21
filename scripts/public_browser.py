"""Verify public visitor workflow locally or against an explicit deployed URL."""
import argparse
import json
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
    return dict(source=url, provider=provider, text="Example Domains", error=None, ms=15,
                sha256="fixture", retained_bytes=15)


def verify(url, real, entry=None, source="https://www.iana.org/help/example-domains", literal="Example Domains"):
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.getenv("WEBBENCH_BROWSER_EXECUTABLE") or None)
        visitor = browser.new_context(viewport={"width": 1280, "height": 900}, accept_downloads=True)
        page = visitor.new_page()
        page.goto(entry or url, wait_until="domcontentloaded", timeout=120000)
        if entry:
            page.locator("#summary", has_text="Defuddle").wait_for(timeout=120000)
            Path(".local").mkdir(exist_ok=True)
            page.screenshot(path=".local/public-research-home.png")
            page.get_by_role("link", name="Run Benchmark").click()
        page.locator("#public-notice").wait_for(timeout=120000)
        assert not page.locator("#token-row").is_visible()
        page.locator("#urls").fill(source)
        page.locator("#objective").fill("Retrieve the expected information from this webpage")
        page.locator("#expected").fill(json.dumps({source: [literal]}))
        page.locator("#authorized").check()
        page.locator("#deadline").fill("15000")
        page.locator("#start").click()
        page.wait_for_function("() => document.getElementById('progress').textContent.includes('completed') || document.getElementById('error').textContent.length > 0", timeout=70000)
        assert not page.locator("#error").text_content(), page.locator("#error").text_content()
        if real:
            Path(".local").mkdir(exist_ok=True)
            page.locator("#builder").screenshot(path=".local/public-benchmark-builder.png")
        assert page.locator("#summary tr", has_text="1/1").count() == 2
        page.locator("#jobs button").first.click()
        page.locator("#evidence", has_text="literal_checks").wait_for()
        page.locator("#rationale").fill("Verified expected text against retained evidence.")
        page.locator("#review-form button").click()
        page.locator("#review-history", has_text="Revision 1").wait_for()
        page.locator("#share-consent").check()
        page.locator("#create-share").click()
        page.locator("#share-link", has_text="/share.html#").wait_for()
        link = page.locator("#share-link").text_content()
        shared_context = browser.new_context()
        shared_page = shared_context.new_page()
        shared_page.goto(link)
        shared_page.locator("#shared-summary tr").first.wait_for()
        assert shared_page.locator("#shared-summary tr").count() == 2
        page.locator("#share-list button").first.click()
        page.locator("#share-list button").first.wait_for(state="detached")
        shared_page.reload()
        shared_page.locator("#share-status", has_text="invalid, expired or revoked").wait_for()
        shared_context.close()
        page.once("dialog", lambda dialog: dialog.accept())
        page.locator("#create-schedule").click()
        page.locator("#schedule-status", has_text="Next due").wait_for()
        page.locator("#cancel-schedule").click()
        page.locator("#schedule-status", has_text="No active schedule").wait_for()
        with page.expect_download() as download:
            page.locator("#report-json").click()
        report = json.loads(Path(download.value.path()).read_text(encoding="utf-8"))
        assert all(row["literal_coverage"] == 1 for row in report["summary"])
        assert all(row["per_url"][0]["literal_coverage"] == 1 for row in report["summary"])
        assert report["state"] == "completed" and report["recommendation"] is None
        assert all(job["result"]["text"] for job in report["jobs"])
        with page.expect_download() as download:
            page.locator("#report-csv").click()
        assert download.value.suggested_filename == "webbench-live.csv"
        with page.expect_download() as download:
            page.locator("#report-pdf").click()
        assert Path(download.value.path()).read_bytes().startswith(b"%PDF-")
        if real:
            Path(".local/public-benchmark-report.pdf").write_bytes(Path(download.value.path()).read_bytes())
        cookie = next(c for c in visitor.cookies() if c["name"] == "webbench_workspace")
        assert cookie["httpOnly"] and cookie["secure"] and cookie["sameSite"] == "Strict"
        run = report["id"]
        stranger = browser.new_context()
        assert stranger.request.get(url.rstrip("/")+f"/api/v1/live/runs/{run}").status == 401
        stranger.request.post(url.rstrip("/")+"/api/v1/live/session", data={})
        assert stranger.request.get(url.rstrip("/")+f"/api/v1/live/runs/{run}").status == 404
        stranger.close()
        invalid = dict(report["config"], urls=["http://127.0.0.1/"])
        response = visitor.request.post(url.rstrip("/")+"/api/v1/live/runs", data=invalid,
                                        headers={"Origin": url.rstrip("/")})
        assert response.status == 422
        page.reload(wait_until="domcontentloaded")
        page.locator("#history-button").click()
        page.locator("#history-list button").first.click()
        page.locator("#progress", has_text="completed").wait_for()
        page.locator("#jobs button").first.click()
        if real:
            Path(".local").mkdir(exist_ok=True)
            page.locator("#workspace").screenshot(path=".local/public-benchmark-result.png")
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        print(json.dumps({"mode": "real" if real else "fixture", "state": report["state"], "summary": report["summary"],
                          "isolation": "passed", "local_url_rejection": "passed", "history": "passed", "mobile": "passed",
                          "review": "passed", "sharing_and_revocation": "passed", "schedule_create_cancel": "passed"}))
        browser.close()


def local(real):
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, WEBBENCH_DB=str(Path(folder)/"test.db"),
            WEBBENCH_PUBLIC="yes", WEBBENCH_LOCAL_PUBLIC_TEST="yes", WEBBENCH_CUSTOM_LIVE="yes",
            WEBBENCH_SESSION_SECRET=secrets.token_urlsafe(40), WEBBENCH_LIVE_DATABASE_URL=""):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        deadline = time.monotonic()+10
        while not server.started and time.monotonic() < deadline:
            time.sleep(.05)
        try:
            assert server.started
            verify(f"http://127.0.0.1:{port}", real)
        finally:
            server.should_exit = True
            thread.join(timeout=30)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", help="explicitly authorized public preview origin")
    parser.add_argument("--entry", help="optional public research entry URL containing Run Benchmark")
    parser.add_argument("--source", default="https://www.iana.org/help/example-domains")
    parser.add_argument("--literal", default="Example Domains")
    parser.add_argument("--live", action="store_true", help="make real requests during local smoke test")
    args = parser.parse_args()
    if args.url:
        verify(args.url, True, args.entry, args.source, args.literal)
    elif args.live:
        local(True)
    else:
        with patch.object(live_lab, "retrieve_isolated", side_effect=fixture):
            local(False)
