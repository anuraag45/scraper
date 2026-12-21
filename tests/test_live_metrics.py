import unittest
from unittest.mock import patch
from pydantic import ValidationError

from webbench.live_lab import LiveConfig, score, coverage_summary
from webbench.live_fetch import extract_text
from webbench.live_ai import assess


class LiveMetrics(unittest.TestCase):
    def test_utf8_budget(self):
        raw = ("<main>" + "界" * 20000 + "</main>").encode()
        for provider in ("direct", "lxml"):
            text, extracted = extract_text(raw, provider, 50000)
            self.assertEqual(extracted, 60000)
            self.assertEqual(len(text.encode()), 49998)
            self.assertEqual(text, "界" * 16666)

    def test_coverage_after_old_cap(self):
        raw = ("<main>" + "界"*12000 + " needle after old cap " + "界"*8000 + "</main>").encode()
        url = "https://example.org/"
        config = {"urls":[url], "expected":{url:["needle after old cap"]}}
        for provider in ("direct", "lxml"):
            for budget, retained, coverage in ((16384, 16383, 0), (50000, 49999, 1)):
                text, size = extract_text(raw, provider, budget)
                self.assertEqual(size, 60022)
                self.assertEqual(len(text.encode()), retained)
                self.assertEqual(score(config, {"source":url,"text":text})["literal_coverage"], coverage)
    def test_scoped_expected(self):
        url = "https://example.org/"
        config = {"urls": [url], "expected": {url: ["Straße  test", "missing"], "global": "title"}}
        result = score(config, {"source": url, "text": "STRASSE\n test TITLE", "error": None})
        self.assertEqual(result["literal_coverage"], 2/3)
        self.assertEqual(coverage_summary([result])["expected_literals"], 3)
        self.assertIsNone(score(config, {"source": url, "error": "timeout"})["literal_coverage"])
        self.assertEqual(score(config, {"source": url, "text": "unrelated"})["literal_coverage"], 0)

    def test_schema_and_quality(self):
        url = "https://example.org/"
        with patch.dict("os.environ", WEBBENCH_PUBLIC="yes"):
            for expected in ({url: []}, {"https://other.org/": ["x"]}, {"name": ["x"]}, {"name": 123}):
                with self.assertRaises(ValidationError):
                    LiveConfig(urls=[url], objective="test", providers=["direct"], authorized=True, expected=expected)
            config = LiveConfig(urls=[url], objective="find alpha beta", providers=["direct"], authorized=True, expected={url:["alpha"]}, text_budget=50000)
        result = score(config.model_dump(), {"source":url, "text":"alpha alpha alpha alpha alpha alpha", "error":None})
        self.assertEqual(result["keyword_coverage"], .5)
        self.assertEqual(result["duplicate_content_ratio"], .5)

    def test_ai_evidence_is_checked(self):
        class Model:
            name = "fixture"
            def ask(self, instruction, data):
                return dict(relevance=1.0, completeness=1.0, factual_consistency=None, explanation="test", evidence=["fabricated"])
        report = {"id":"fixture", "config":{"objective":"test"}, "jobs":[{"n":0,"provider":"direct","state":"done","result":{"text":"original"}}]}
        self.assertIn("error", assess(report, "", Model(), 1)["rows"][0])
