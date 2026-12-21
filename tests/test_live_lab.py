import os
import socket
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from webbench import live_fetch, live_lab, store
from webbench.api import app


class LiveWorkflow(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, WEBBENCH_DB=directory+"/test.db", WEBBENCH_TOKEN="x"*28,
                                     WEBBENCH_CUSTOM_LIVE="yes", WEBBENCH_LIVE_HOSTS="example.org"))
        self.client = self.enterContext(TestClient(app))
        self.headers = {"Authorization": "Bearer " + "x"*28, "Idempotency-Key": "test"}
        self.path = "/api/v1/live/runs"
        self.config = {"urls": ["https://example.org/"], "objective": "Find a title", "providers": ["direct", "lxml"],
                       "expected": {"title": "Example Domain"}}

    def submit(self):
        response = self.client.post(self.path, json=self.config, headers=self.headers)
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()["id"]

    def test_private_results_and_execution(self):
        run = self.submit()
        self.assertEqual(self.submit(), run)
        self.assertEqual(self.client.get(self.path).status_code, 401)
        self.assertEqual(self.client.get(self.path+"/"+run).status_code, 401)
        def results(url, provider, *args):
            return {"error": None, "text": "Example Domain", "ms": 12} if provider == "direct" else {"error": "timeout", "ms": 100}
        with patch.object(live_lab, "retrieve", side_effect=results), patch.object(live_lab.time, "sleep"):
            self.assertTrue(live_lab.work())
            self.assertTrue(live_lab.work())
            self.assertFalse(live_lab.work())
        report = self.client.get(self.path+"/"+run, headers=self.headers).json()
        self.assertEqual(report["state"], "completed")
        self.assertIsNone(report["recommendation"])
        self.assertEqual(report["summary"][0]["literal_coverage"], 1)
        self.assertIsNone(report["summary"][0]["factual_accuracy"])
        self.assertEqual(report["summary"][1]["success_rate"], 0)
        self.assertIn("timeout", self.client.get(self.path+"/"+run+"/csv", headers=self.headers).text)

    def test_cancel_and_expired_claim(self):
        run = self.submit()
        response = self.client.post(self.path+"/"+run+"/cancel", json={}, headers=self.headers)
        self.assertEqual(response.json()["state"], "cancelled")
        self.assertFalse(live_lab.work())
        self.headers["Idempotency-Key"] = "second"
        run = self.submit()
        with store.db() as conn:
            conn.execute("UPDATE live_jobs SET state='running',lease=0 WHERE run=?", (run,))
        self.assertFalse(live_lab.work())
        report = live_lab.report(run)
        self.assertEqual(report["jobs"][0]["result"]["error"], "worker_lease_expired")
        self.assertIsNone(report["recommendation"])

    def test_warmups_and_distribution(self):
        self.config.update(providers=["direct"], repetitions=3, warmups=1)
        run = self.submit()
        outputs = [{"error":None,"text":"Example Domain","ms":n} for n in (999, 10, 20, 30)]
        with patch.object(live_lab, "retrieve", side_effect=outputs), patch.object(live_lab.time, "sleep"):
            for _ in outputs:
                self.assertTrue(live_lab.work())
        row = live_lab.report(run)["summary"][0]
        self.assertEqual((row["attempts"],row["median_ms"],row["p95_ms"],row["min_ms"],row["max_ms"],row["stdev_ms"]), (3,20,30,10,30,10))

    def test_allowlist_and_disabled(self):
        for url in ("https://127.0.0.1", "https://example.org@localhost/", "https://example.org:8080/", "file:///a"):
            self.config["urls"] = [url]
            self.assertEqual(self.client.post(self.path, json=self.config, headers=self.headers).status_code, 422)
        self.config["urls"] = ["https://example.org/"]
        with patch.dict(os.environ, WEBBENCH_CUSTOM_LIVE="no"):
            self.assertEqual(self.client.post(self.path, json=self.config, headers=self.headers).status_code, 503)

    def test_pinned_dns_rejects_mixed_answers(self):
        entries = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443)) for ip in ("8.8.8.8", "127.0.0.1")]
        with patch.object(socket, "getaddrinfo", return_value=entries):
            with self.assertRaises(live_fetch.RetrievalError):
                live_fetch.resolve("example.org", 443)
        with patch.object(socket, "getaddrinfo", return_value=entries[:1]):
            self.assertEqual(live_fetch.resolve("example.org", 443), "8.8.8.8")

    def test_export_injection_and_unverified_accuracy(self):
        self.assertEqual(live_lab.csv_safe(" =1+1"), "' =1+1")
        result = live_lab.score({"expected": {}}, {"text": "a"})
        self.assertIsNone(result["literal_coverage"])
        self.assertIsNone(result["factual_accuracy"])
