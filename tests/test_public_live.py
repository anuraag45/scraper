import io
import json
import os
import socket
import subprocess
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from pypdf import PdfReader

from webbench import live_access, live_db, live_fetch, live_lab
from webbench.api import app, live_calls, live_writes


def result(*args):
    return {"source": args[0], "provider": args[1], "error": None, "text": "Example Domain", "ms": 20}


class PublicWorkflow(unittest.TestCase):
    postgres_url = ""

    def setUp(self):
        if self.postgres_url:
            parsed = urlsplit(self.postgres_url)
            if parsed.hostname not in {"localhost", "127.0.0.1"} or parsed.path != "/webbench_test":
                raise ValueError("integration tests require a disposable loopback webbench_test database")
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, WEBBENCH_DB=directory + "/test.db", WEBBENCH_PUBLIC="yes",
            WEBBENCH_SESSION_SECRET="a" * 48, WEBBENCH_CUSTOM_LIVE="yes", WEBBENCH_LOCAL_PUBLIC_TEST="yes",
            WEBBENCH_LIVE_DATABASE_URL=self.postgres_url))
        live_calls.clear()
        live_writes.clear()
        self.enterContext(patch.object(live_lab, "worker_loop"))
        self.first = self.enterContext(TestClient(app, base_url="https://testserver"))
        self.second = self.enterContext(TestClient(app, base_url="https://testserver"))
        if self.postgres_url:
            with live_db.transaction() as connection:
                connection.execute("DELETE FROM live_schedules")
                connection.execute("DELETE FROM live_jobs")
                connection.execute("DELETE FROM live_runs")
                connection.execute("DELETE FROM live_usage")
        self.origin = {"Origin": "https://testserver"}
        self.path = "/api/v1/live/runs"
        self.config = {"urls": ["https://example.org/"], "objective": "Find a title", "providers": ["direct", "lxml"],
                       "expected": {"title": "Example Domain"}, "authorized": True}

    def session(self, client):
        response = client.post("/api/v1/live/session", json={}, headers={**self.origin, "X-WebBench-Client": "api"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("HttpOnly", response.headers["set-cookie"])
        self.assertIn("Secure", response.headers["set-cookie"])
        self.assertIn("SameSite=strict", response.headers["set-cookie"])
        return response.json()["api_token"]

    def submit(self, client, key="same", config=None):
        return client.post(self.path, json=config or self.config, headers={**self.origin, "Idempotency-Key": key})

    def test_public_recommendation_across_quota_windows(self):
        self.session(self.first)
        self.session(self.second)
        def retrieve(url, provider, *args):
            return dict(result(url, provider), ms=10 if provider == "direct" else 30)

        def complete(client, key, config=None):
            response = self.submit(client, key, config)
            self.assertEqual(response.status_code, 202, response.text)
            with patch.object(live_lab, "retrieve_isolated", side_effect=retrieve), patch.object(live_lab.time, "sleep"):
                while live_lab.work():
                    pass
            return client.get(self.path + "/" + response.json()["id"]).json()

        config = dict(self.config, repetitions=2)
        now = time.time()
        for i in range(2):
            self.assertIsNone(complete(self.first, str(i), config)["recommendation"])
        self.assertEqual(self.submit(self.first, "over", config).status_code, 429)
        with patch("time.time", return_value=now + 86460):
            self.assertIsNone(complete(self.second, "other", config)["recommendation"])
            self.assertIsNone(complete(self.first, "changed", dict(config, objective="Different"))["recommendation"])
            previous = self.first.get(self.path).json()
            for row in previous:
                self.assertIsNone(self.first.get(self.path + "/" + row["id"]).json()["recommendation"])
            report = complete(self.first, "again", config)
            self.assertEqual(report["recommendation"], "direct")
            self.assertEqual(report["summary"][0]["attempts"], 2)
            self.assertEqual(report["recommendation_summary"][0]["attempts"], 6)

    def test_workspace_isolation_and_csrf(self):
        token = self.session(self.first)
        self.session(self.second)
        self.assertEqual(self.first.post(self.path, json=self.config, headers={"Origin": "https://evil.example"}).status_code, 403)
        self.assertEqual(self.first.post(self.path, json=self.config).status_code, 403)
        first = self.submit(self.first)
        second = self.submit(self.second)
        self.assertEqual(first.status_code, 202, first.text)
        self.assertEqual(second.status_code, 202, second.text)
        run = first.json()["id"]
        self.assertNotEqual(run, second.json()["id"])
        self.assertEqual(self.submit(self.first).json()["id"], run)
        for suffix in ("", "/status", "/report", "/csv", "/pdf"):
            self.assertEqual(self.second.get(self.path+"/"+run+suffix).status_code, 404)
        for suffix in ("/cancel", "/delete"):
            self.assertEqual(self.second.post(self.path+"/"+run+suffix, json={}, headers=self.origin).status_code, 404)
        self.assertEqual([row["id"] for row in self.first.get(self.path).json()], [run])
        self.assertEqual(self.second.get(self.path+"/"+run, headers={"Authorization": "Bearer " + token + "x"}).status_code, 401)
        # API bearer authentication is usable without a browser cookie.
        with TestClient(app, base_url="https://testserver") as agent:
            self.assertEqual(agent.get(self.path+"/"+run, headers={"Authorization": "Bearer " + token}).status_code, 200)

    def test_live_progress_persistence_and_delete(self):
        token = self.session(self.first)
        run = self.submit(self.first).json()["id"]
        self.assertEqual(self.first.get(self.path+"/"+run+"/status").json()["state"], "queued")
        with patch.object(live_lab, "retrieve_isolated", side_effect=result), patch.object(live_lab.time, "sleep"):
            self.assertTrue(live_lab.work())
            status = self.first.get(self.path+"/"+run+"/status").json()
            self.assertEqual(status["state"], "running")
            self.assertNotIn("text", status["jobs"][0]["result"])
            self.assertTrue(live_lab.work())
        # Reinitialize and authenticate from a fresh client to verify durable history.
        with TestClient(app, base_url="https://testserver") as reopened:
            report = reopened.get(self.path+"/"+run, headers={"Authorization": "Bearer " + token}).json()
            self.assertEqual(report["state"], "completed")
            self.assertEqual(report["jobs"][0]["result"]["text"], "Example Domain")
            self.assertEqual(report["summary"][0]["literal_coverage"], 1)
            self.assertIsNone(report["summary"][0]["factual_accuracy"])
        self.assertEqual(self.first.get(self.path+"/"+run+"/csv").status_code, 200)
        pdf = self.first.get(self.path+"/"+run+"/pdf")
        self.assertEqual(pdf.headers["content-type"], "application/pdf")
        pages = PdfReader(io.BytesIO(pdf.content)).pages
        text = " ".join(page.extract_text() for page in pages)
        self.assertIn("WebBench retrieval report", text)
        self.assertIn("Request evidence", text)
        self.assertEqual(self.first.post(self.path+"/"+run+"/delete", json={}, headers=self.origin).status_code, 200)
        self.assertEqual(self.first.get(self.path+"/"+run).status_code, 404)

    def test_quotas_survive_cancellation_and_deletion(self):
        self.session(self.first)
        config = dict(self.config, repetitions=2)
        for key in ("one", "two"):
            response = self.submit(self.first, key, config)
            self.assertEqual(response.status_code, 202, response.text)
            run = response.json()["id"]
            self.assertEqual(self.first.post(self.path+"/"+run+"/cancel", json={}, headers=self.origin).status_code, 200)
            self.assertEqual(self.first.post(self.path+"/"+run+"/delete", json={}, headers=self.origin).status_code, 200)
        self.assertEqual(self.submit(self.first, "three", config).status_code, 429)
        self.session(self.second)
        with patch.object(live_access, "GLOBAL_JOBS", 8):
            self.assertEqual(self.submit(self.second, "global").status_code, 429)

    def test_versioned_reviews_share_capability_and_schedule(self):
        self.session(self.first)
        self.session(self.second)
        run = self.submit(self.first).json()["id"]
        prefix = self.path + "/" + run
        with patch.object(live_lab, "retrieve_isolated", side_effect=result), patch.object(live_lab.time, "sleep"):
            self.assertTrue(live_lab.work())
            self.assertTrue(live_lab.work())
        review = {"base_revision": 0, "verdict": "pass", "rationale": "Title present"}
        self.assertEqual(self.second.post(prefix+"/reviews/0", json=review, headers=self.origin).status_code, 404)
        self.assertEqual(self.first.post(prefix+"/reviews/0", json=review, headers=self.origin).status_code, 201)
        self.assertEqual(self.first.post(prefix+"/reviews/0", json=review, headers=self.origin).status_code, 409)
        self.assertEqual(self.first.post(prefix+"/reviews/0", json=dict(review, base_revision=1, verdict="fail"), headers=self.origin).status_code, 201)
        self.assertEqual(len(self.first.get(prefix+"/reviews/0").json()), 2)
        self.assertEqual(self.first.get(prefix+"/calibration").json()["agreement"], 0)
        self.assertEqual(self.second.post(prefix+"/shares", json={"consent": True}, headers=self.origin).status_code, 404)
        share = self.first.post(prefix+"/shares", json={"consent": True}, headers=self.origin)
        self.assertEqual(share.status_code, 201, share.text)
        share = share.json()
        url = "/api/v1/live/shared"
        auth = {"Authorization": "Share " + share["path"].split("#")[1]}
        public = self.second.get(url, headers=auth).json()
        self.assertIn("summary", public)
        self.assertNotIn("jobs", public)
        self.assertNotIn("config", public)
        self.assertNotIn("per_url", public["summary"][0])
        self.assertEqual(self.second.post(prefix+"/shares/"+share["id"]+"/revoke", json={}, headers=self.origin).status_code, 404)
        self.assertEqual(self.first.post(prefix+"/shares/"+share["id"]+"/revoke", json={}, headers=self.origin).status_code, 200)
        self.assertEqual(self.second.get(url, headers=auth).status_code, 404)
        expired = self.first.post(prefix+"/shares", json={"consent": True}, headers=self.origin).json()
        with live_db.transaction() as conn:
            conn.execute("UPDATE live_shares SET expires=? WHERE id=?", (time.time()-1, expired["id"]))
        self.assertEqual(self.second.get(url, headers={"Authorization": "Share "+expired["path"].split("#")[1]}).status_code, 404)
        self.assertEqual(self.second.post(prefix+"/schedule", json={}, headers=self.origin).status_code, 404)
        schedule = self.first.post(prefix+"/schedule", json={}, headers=self.origin)
        self.assertEqual(schedule.status_code, 201, schedule.text)
        self.assertIsNone(self.second.get("/api/v1/live/schedule").json())
        with live_db.transaction() as conn:
            conn.execute("UPDATE live_schedules SET next_due=?", (time.time()-1,))
        with patch.dict(os.environ, WEBBENCH_SCHEDULER_SECRET="s"*40):
            tick = "/api/v1/live/scheduler/tick"
            self.assertEqual(self.first.post(tick, json={}, headers=self.origin).status_code, 401)
            self.assertEqual(self.first.post(tick, json={}, headers={"Authorization": "Bearer "+"s"*40}).json()["queued"], 1)
            self.assertEqual(self.first.post(tick, json={}, headers={"Authorization": "Bearer "+"s"*40}).json()["queued"], 0)
        self.assertEqual(self.first.post("/api/v1/live/schedule/cancel", json={}, headers=self.origin).status_code, 200)
        self.assertEqual(self.first.post(prefix+"/delete", json={}, headers=self.origin).status_code, 200)

    def test_matched_history_and_rerun(self):
        self.session(self.first)
        self.session(self.second)
        before = self.submit(self.first).json()["id"]
        with patch.object(live_lab, "retrieve_isolated", side_effect=lambda *args: dict(result(*args), sha256="old")), \
             patch.object(live_lab.time, "sleep"):
            self.assertTrue(live_lab.work())
            self.assertTrue(live_lab.work())
        response = self.first.post(self.path+"/"+before+"/rerun", json={}, headers={**self.origin,"Idempotency-Key":"repeat"})
        self.assertEqual(response.status_code, 202, response.text)
        after = response.json()["id"]
        with patch.object(live_lab, "retrieve_isolated", side_effect=[{"error": "timeout", "ms": 100},
                {"text":"Example Domain", "error":None, "ms":15, "sha256":"new"}]), patch.object(live_lab.time, "sleep"):
            self.assertTrue(live_lab.work())
            self.assertTrue(live_lab.work())
        path = f"/api/v1/live/compare?before={before}&after={after}"
        data = self.first.get(path).json()
        self.assertEqual(data["observed_regressions"], 1)
        self.assertEqual(data["changed_content"], 1)
        self.assertEqual(self.second.get(path).status_code, 404)

    def test_auth_and_boundaries(self):
        self.assertEqual(self.first.get(self.path).status_code, 401)
        self.session(self.first)
        for url in ("https://127.0.0.1", "https://[::1]/", "https://foo.internal/", "http://169.254.169.254/",
                    "https://example.org@localhost/", "https://example.org:8080/", "file:///etc/passwd", "http://2130706433/"):
            self.assertEqual(self.submit(self.first, config=dict(self.config, urls=[url])).status_code, 422, url)
        self.assertEqual(self.submit(self.first, config=dict(self.config, authorized=False)).status_code, 422)
        self.assertEqual(self.submit(self.first, config=dict(self.config, repetitions=3)).status_code, 422)
        self.assertEqual(self.first.post(self.path, content="x"*9000, headers=self.origin).status_code, 413)
        self.assertEqual(self.first.post("/api/v1/runs", json={}, headers=self.origin).status_code, 401)


@unittest.skipUnless(os.getenv("WEBBENCH_TEST_POSTGRES_URL"), "dedicated PostgreSQL integration database unavailable")
class PostgresWorkflow(PublicWorkflow):
    postgres_url = os.getenv("WEBBENCH_TEST_POSTGRES_URL", "")


class NetworkSecurity(unittest.TestCase):
    def test_special_addresses(self):
        for address in ("127.0.0.1", "0.0.0.0", "10.1.2.3", "100.100.100.200", "169.254.169.254", "192.0.0.9",
                        "224.0.0.1", "::1", "::ffff:8.8.8.8", "64:ff9b::a9fe:a9fe", "2002:7f00:1::", "fe80::1"):
            self.assertFalse(live_fetch.safe_ip(address), address)
        self.assertTrue(live_fetch.safe_ip("8.8.8.8"))
        self.assertTrue(live_fetch.safe_ip("2606:4700:4700::1111"))

    def test_connection_uses_pinned_address_without_dns(self):
        connection = MagicMock()
        connection.getpeername.return_value = ("8.8.8.8", 443)
        context = MagicMock()
        with patch.object(socket, "socket", return_value=connection), patch.object(socket, "getaddrinfo") as dns, \
             patch.object(live_fetch.ssl, "create_default_context", return_value=context):
            pinned = live_fetch.PinnedConnection("example.org", "8.8.8.8", 443, True, 2)
            pinned.connect()
            dns.assert_not_called()
            connection.connect.assert_called_once_with(("8.8.8.8", 443))
            context.wrap_socket.assert_called_once_with(connection, server_hostname="example.org")

    def test_redirect_and_content_limits_before_second_request(self):
        with patch.dict(os.environ, WEBBENCH_PUBLIC="yes"), patch.object(live_fetch, "resolve", return_value="8.8.8.8"), \
             patch.object(live_fetch, "PinnedConnection") as pinned:
            response = pinned.return_value.getresponse.return_value
            response.status = 302
            response.getheader.return_value = "https://localhost/"
            with self.assertRaises(live_fetch.RetrievalError):
                live_fetch.fetch("https://example.org/", time.monotonic()+3)
            self.assertEqual(pinned.call_count, 1)
            response.getheader.return_value = "https://different.example/"
            with self.assertRaisesRegex(live_fetch.RetrievalError, "redirect_host_not_allowed"):
                live_fetch.fetch("https://example.org/", time.monotonic()+3)
            response.status = 200
            response.getheader.side_effect = lambda name, default="": {"Content-Type":"text/html", "Content-Length":str(live_fetch.LIMIT+1)}.get(name, default)
            with self.assertRaisesRegex(live_fetch.RetrievalError, "response_too_large"):
                live_fetch.fetch("https://example.org/", time.monotonic()+3)
            response.read1.assert_not_called()

    def test_isolated_deadline_and_no_credentials(self):
        with patch.dict(os.environ, WEBBENCH_SESSION_SECRET="secret", WEBBENCH_LIVE_DATABASE_URL="secret", OPENAI_API_KEY="secret"), \
             patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("python", 2)) as child:
            result = live_fetch.retrieve_isolated("https://example.org/", "direct", 1000, 1000)
            self.assertEqual(result["error"], "timeout")
            self.assertEqual(child.call_args.kwargs["timeout"], 2)
            for key in ("WEBBENCH_SESSION_SECRET", "WEBBENCH_LIVE_DATABASE_URL", "OPENAI_API_KEY"):
                self.assertNotIn(key, child.call_args.kwargs["env"])

    def test_session_tampering_and_expiry(self):
        with patch.dict(os.environ, WEBBENCH_SESSION_SECRET="a"*48):
            token = live_access.issue()
            self.assertTrue(live_access.verify(token))
            self.assertIsNone(live_access.verify(token + "x"))
            with patch.object(time, "time", return_value=time.time()+live_access.SESSION_AGE+1):
                self.assertIsNone(live_access.verify(token))
