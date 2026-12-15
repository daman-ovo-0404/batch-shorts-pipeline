"""Exercise the scoring logic offline, with no model or synthetic quality claims."""

import tempfile
import unittest
from pathlib import Path

from check import by_id, score


class Scoring(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name)
        for path in ("a/x.mp4", "b/x.mp4", "c/y.mp4"):
            (self.source / path).parent.mkdir()
            (self.source / path).touch()
        self.gold = by_id(
            [
                {"id": "p", "query": "有", "expected": ["a/x.mp4", "c/y.mp4"]},
                {"id": "n", "query": "无", "expected": []},
            ]
        )
        self.results = by_id(
            [
                {"id": "n", "query": "无", "hits": []},
                {
                    "id": "p",
                    "query": "有",
                    "hits": [
                        {"path": str(self.source / path), "score": score}
                        for path, score in zip(
                            ("b/x.mp4", "a/x.mp4", "a/x.mp4", "c/y.mp4"), (0.9, 0.8, 0.7, 0.6)
                        )
                    ],
                },
            ]
        )

    def test_rank_and_repeated_asset(self):
        report = score(self.source, self.gold, self.results, 3)
        self.assertEqual(report["details"][0]["first_correct_rank"], 2)
        self.assertEqual(report["hit_at_1"], 0)
        self.assertEqual(report["hit_at_k"], 1)
        self.assertEqual(report["recall_at_k"], 0.5)
        self.assertEqual(report["missing_rejection"], 1)

    def test_miss_and_false_accept(self):
        self.results["n"]["hits"] = self.results["p"]["hits"]
        report = score(self.source, self.gold, self.results, 1)
        self.assertEqual(report["hit_at_k"], 0)
        self.assertEqual(report["missing_rejection"], 0)

    def test_missing_result_is_not_a_rejection(self):
        del self.results["n"]
        with self.assertRaises(ValueError):
            score(self.source, self.gold, self.results, 3)


if __name__ == "__main__":
    unittest.main()
