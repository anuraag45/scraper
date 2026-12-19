import unittest
from webbench.data import dataset, manifest, task
from webbench.retrieval import legacy, retrieve, score


class Grounding(unittest.TestCase):
    def test_manifest(self):
        self.assertEqual(manifest()["count"], 360)
        self.assertNotEqual(manifest()["sha256"], manifest(13)["sha256"])

    def test_legacy(self):
        doc = '<div class="quote"><q class="text">A</q><i class="author">B</i></div>'
        self.assertEqual(next(legacy(doc)), {"text": "A", "author": "B", "tags": []})

    def test_no_labels(self):
        for row in dataset().values():
            request = task(row)
            self.assertFalse({"split", "expected", "evidence", "id"} & request.keys())
            self.assertEqual(score(row, retrieve("verify", request))["success"], 1, row["id"])

    def test_bad_citations(self):
        row = next(iter(dataset().values()))
        self.assertFalse(score(row, dict(answer=row["expected"], refs=["fake"]))["success"])

    def test_duplicate_results(self):
        row = dataset()["holdout-search-00"]
        pair = row["expected"][:1] * 2
        metrics = score(row, dict(answer=pair, refs=pair))
        self.assertEqual(metrics["recall2"], .5)
        self.assertEqual(metrics["success"], 0)
