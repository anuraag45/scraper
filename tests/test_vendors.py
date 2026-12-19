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

    def test_credentialed_extract_contract(self):
        from webbench.real_eval import PEP508, assess
        def handle(req):
            self.assertEqual(req.url.host, "api.tavily.com")
            self.assertEqual(req.url.path, "/extract")
            self.assertEqual(json.loads(req.content)["urls"], [PEP508])
            return httpx.Response(200, json={"results": [{"url": PEP508, "raw_content": "platform_machine"}]})
        gateway = mock(handle)
        self.assertEqual(gateway.call("tavily_extract", retrieval_url=PEP508)["data"][0]["text"], "platform_machine")
        with self.assertRaises(ValueError):
            gateway.call("firecrawl", retrieval_url="https://127.0.0.1/")
        self.assertTrue(assess({"answer": None, "citation": None}, None, PEP508)["correct"])
        self.assertTrue(assess({"answer": "invented", "citation": PEP508}, None, PEP508)["unsupported_claim"])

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
        self.assertEqual(len(output["selection_summary"]), 6)

    def test_independent_judge_contracts_and_calibration(self):
        row = dataset()["calibration-research-01"]
        verdict = dict(verdict="pass", refs=["s0"], confidence=.8)
        raw = json.dumps(verdict)

        def handle(req):
            body = json.loads(req.content)
            self.assertNotIn("tools", body)
            if req.url.host == "api.anthropic.com":
                self.assertEqual(req.headers["anthropic-version"], "2026-10-21")
                self.assertIn("system", body)
                self.assertEqual(body["max_tokens"], 512)
                return httpx.Response(200, json={"content": [{"type":"text", "text":raw}], "stop_reason":"end_turn",
                                                "usage":{"input_tokens":10, "output_tokens":5}})
            if req.url.host == "generativelanguage.googleapis.com":
                self.assertEqual(req.url.path, "/v1beta/models/gemini-test:generateContent")
                self.assertIn("x-goog-api-key", req.headers)
                self.assertEqual(body["generationConfig"]["responseMimeType"], "application/json")
                return httpx.Response(200, json={"candidates":[{"finishReason":"STOP", "content":{"parts":[{"text":raw}]}}],
                                                "usageMetadata":{"promptTokenCount":10}})
            self.assertEqual(req.url.host, "127.0.0.1")
            self.assertEqual(body["max_tokens"], 1024)
            return httpx.Response(200, json={"choices":[{"message":{"content":raw}}]})

        gateway = mock(handle, 30)
        models = [Chat(name, gateway) for name in ("anthropic:claude-test", "gemini:gemini-test", "local:model:latest")]
        report = panel(models, [(row, {}, True)])
        for result in report["calibration"]["models"].values():
            self.assertAlmostEqual(result["brier"], .04)
            self.assertAlmostEqual(result["ece"], .2)
            self.assertEqual(result["accuracy"], 1)
        self.assertEqual(len(report["calibration"]["pairwise"]), 3)
        self.assertTrue(all(pair["agreement"] == 1 for pair in report["calibration"]["pairwise"]))
        with self.assertRaises(ValueError):
            Chat("gemini:../bad", gateway).ask("JSON", {})

    def test_matched_judge_sensitivity(self):
        from webbench.judge import sensitivity

        class StableJudge:
            name = "fixture"

            def ask(self, instruction, data):
                return {"verdict": "pass", "refs": ["s0"], "confidence": 1.0}

        row = dataset()["calibration-research-01"]
        report = sensitivity([StableJudge()], [(row, {}, True)])
        self.assertEqual(len(report["observations"]), 6)
        self.assertEqual(len(report["matched"]), 5)
        self.assertTrue(all(row["verdict_consistency"] == 1 for row in report["matched"]))

    def test_public_anchor(self):
        from webbench.vendors import probe_score, TARGET
        docs = [{"url": TARGET+".invalid"}, {"url": TARGET+"?ref=abc"}]
        self.assertEqual(probe_score("search", docs)["reciprocal_rank_at_5"], .5)
        self.assertTrue(probe_score("scrape", [{"text": "# Example Domains"}])["heading_present"])
        self.assertIsNone(probe_score("search", None))
