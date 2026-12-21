import unittest

from webbench.live_lab import score, coverage_summary
from webbench.live_fetch import extract_text


class LiveMetrics(unittest.TestCase):
    def test_utf8_budget(self):
        raw = ("<main>" + "界" * 20000 + "</main>").encode()
        for provider in ("direct", "lxml"):
            text, extracted = extract_text(raw, provider, 50000)
            self.assertEqual(extracted, 60000)
            self.assertEqual(len(text.encode()), 49998)
            self.assertEqual(text, "界" * 16666)
    def test_scoped_expected(self):
        url = "https://example.org/"
        config = {"urls": [url], "expected": {url: ["Straße  test", "missing"], "global": "title"}}
        result = score(config, {"source": url, "text": "STRASSE\n test TITLE", "error": None})
        self.assertEqual(result["literal_coverage"], 2/3)
        self.assertEqual(coverage_summary([result])["expected_literals"], 3)
        self.assertIsNone(score(config, {"source": url, "error": "timeout"})["literal_coverage"])
        self.assertEqual(score(config, {"source": url, "text": "unrelated"})["literal_coverage"], 0)
