import unittest

from webbench.live_lab import score, coverage_summary


class LiveMetrics(unittest.TestCase):
    def test_scoped_expected(self):
        url = "https://example.org/"
        config = {"urls": [url], "expected": {url: ["Straße  test", "missing"], "global": "title"}}
        result = score(config, {"source": url, "text": "STRASSE\n test TITLE", "error": None})
        self.assertEqual(result["literal_coverage"], 2/3)
        self.assertEqual(coverage_summary([result])["expected_literals"], 3)
        self.assertIsNone(score(config, {"source": url, "error": "timeout"})["literal_coverage"])
        self.assertEqual(score(config, {"source": url, "text": "unrelated"})["literal_coverage"], 0)
