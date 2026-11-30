from __future__ import annotations

import unittest

from concert_discovery.musicbrainz import _pick


class TestPick(unittest.TestCase):
    def test_picks_name_match_with_score(self) -> None:
        candidates = [
            {"id": "wrong", "name": "Phoebe Bridgers Tribute", "score": 100},
            {"id": "right", "name": "Phoebe Bridgers", "score": 95},
        ]
        best = _pick(candidates, "Phoebe Bridgers", 80)
        self.assertIsNotNone(best)
        self.assertEqual(best["id"], "right")

    def test_rejects_low_score(self) -> None:
        candidates = [{"id": "x", "name": "Phoebe Bridgers", "score": 50}]
        self.assertIsNone(_pick(candidates, "Phoebe Bridgers", 80))

    def test_rejects_non_match(self) -> None:
        candidates = [{"id": "x", "name": "Some Other Band", "score": 100}]
        self.assertIsNone(_pick(candidates, "Phoebe Bridgers", 80))


if __name__ == "__main__":
    unittest.main()
