import unittest

from webbench.fixture_lab import evaluate, FAMILIES, generate


class IndependentFixtures(unittest.TestCase):
    def test_manifest_split_integrity(self):
        first = generate()
        self.assertEqual(first, generate())
        self.assertEqual(len(first), 60)
        self.assertEqual(len({r["sha256"] for r in first}), len(first))
        sets = [set(families) for families in FAMILIES.values()]
        self.assertEqual(sum(map(len, sets)), len(set.union(*sets)))
        self.assertEqual({row["split"] for row in first}, set(FAMILIES))

    def test_report_is_measured_fixture_only(self):
        report = evaluate()
        self.assertEqual(report["mode"], "synthetic_fixture")
        self.assertEqual(len(report["rows"]), report["count"]*2)
        self.assertTrue(all(0 <= row["coverage"] <= 1 for row in report["rows"]))
        self.assertTrue(any(row["coverage"] < 1 for row in report["rows"] if row["family"] == "unicode_spacing"))
