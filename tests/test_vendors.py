import json
import unittest
import httpx

from webbench.judge import Chat, grade, panel, selection
from webbench.data import dataset
from webbench.vendors import Gateway


def mock(handler, n=10):
    return Gateway(attempts=n, transport=httpx.MockTransport(handler), spacing=0)


class Contracts(unittest.TestCase):
    def test_providers(self):
        def handle(req):
            body = json.loads(req.content)
            host = req.url.host
            self.assertEqual(req.method, "POST")
            self.assertTrue("authorization" in req.headers or "x-api-key" in req.headers)
            if "tinyfish" in host:
                self.assertEqual(req.url.path, "/v1/automation/run-sse")
                return httpx.Response(200, text='data: {"type":"COMPLETE","status":"COMPLETED","result":{}}\n')
            if "firecrawl" in host:
                self.assertEqual(body["formats"], ["markdown"])
                return httpx.Response(200, json=dict(success=True, data={"markdown": "ok"}))
            key = {"api.exa.ai": "text", "api.tavily.com": "content", "api.parallel.ai": "excerpts"}[host]
            self.assertIn("search_queries" if key == "excerpts" else "query", body)
            return httpx.Response(200, json={"results": [{"url": "https://example.com/",
                                                          key: ["ok"] if key == "excerpts" else "ok"}]})
        batch = mock(handle).batch(["tavily", "parallel", "exa", "firecrawl", "tinyfish"])
        self.assertTrue(all(r["data"] and not r["error"] for r in batch))

    def test_fail_closed(self):
        for status, error in [(302, "http_error"), (429, "rate_limited"), (200, "schema")]:
            gateway = mock(lambda req: httpx.Response(status, text="bad", headers={"Retry-After": "60"}))
            for _ in range(3):
                self.assertEqual(gateway.call("exa")["error"], error)
            self.assertEqual(gateway.call("exa")["error"], "circuit_open")
        self.assertEqual(mock(None, 0).remaining, 0)
        self.assertEqual(mock(lambda req: None, 0).call("exa")["error"], "attempt_cap")

    def test_grading(self):
        row = dataset()["calibration-research-01"]

        def model(doc):
            answer = {"choices": [{"message": {"content": json.dumps(doc)}}]}
            return Chat("fixture", mock(lambda req: httpx.Response(200, json=answer)))

        good = model(dict(verdict="pass", refs=["s0"], confidence=.9))
        bad = model(dict(verdict="fail", refs=["fabricated"], confidence=.9))
        with self.assertRaises(ValueError):
            grade(bad, row, {})
        vote = panel([good, bad], [(row, {}, True)])
        self.assertEqual(vote["counts"]["invalid"], 1)
        decision = selection(model({"tool": "T0"}), row, {}, 1, True, 6)
        self.assertTrue(decision["compliant"])

    def test_model_protocol(self):
        from webbench.model_lab import run

        class Abstainer:
            name = "scripted"

            def ask(self, instruction, data):
                if "options" in data:
                    return {"tool": None}
                return {"verdict": "abstain", "refs": [], "confidence": 0.0}

        output = run([Abstainer()], 1)
        self.assertEqual(len(output["actions"]), 24)
        self.assertEqual(output["grading"]["counts"]["abstentions"], 2)

    def test_public_anchor(self):
        from webbench.vendors import probe_score, TARGET
        docs = [{"url": TARGET+".invalid"}, {"url": TARGET+"?ref=abc"}]
        self.assertEqual(probe_score("search", docs)["reciprocal_rank_at_5"], .5)
        self.assertTrue(probe_score("scrape", [{"text": "# Example Domains"}])["heading_present"])
        self.assertIsNone(probe_score("search", None))
