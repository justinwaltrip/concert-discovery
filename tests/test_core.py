from __future__ import annotations

import unittest

from concert_discovery.artists import Artist, parse_artists, unique_names, upsert_block
from concert_discovery.geo import haversine_km
from concert_discovery.matching import names_match, normalize


class TestArtists(unittest.TestCase):
    def test_parse_sections_and_comments(self) -> None:
        text = """
        # comment
        [justin]
        Phoebe Bridgers
        Big Thief

        [marissa]
        Taylor Swift
        """
        artists = parse_artists(text)
        self.assertEqual(
            artists,
            [
                Artist("Phoebe Bridgers", "justin"),
                Artist("Big Thief", "justin"),
                Artist("Taylor Swift", "marissa"),
            ],
        )

    def test_unique_names_casefold(self) -> None:
        artists = parse_artists("[a]\nPhoebe Bridgers\n[b]\nphoebe bridgers\nBig Thief")
        self.assertEqual(unique_names(artists), ["Phoebe Bridgers", "Big Thief"])


class TestManagedBlock(unittest.TestCase):
    def test_appends_with_section(self) -> None:
        text = "[marissa]\nTaylor Swift\n"
        out = upsert_block(text, ["Big Thief"])
        self.assertIn("[marissa]\nTaylor Swift", out)
        self.assertIn("# >>> sone favorites (auto-managed, do not edit)\n[justin]\nBig Thief", out)
        self.assertTrue(out.endswith("# <<< sone favorites (auto-managed, do not edit)\n"))

    def test_replaces_existing_block_idempotently(self) -> None:
        once = upsert_block("[marissa]\nTaylor Swift\n", ["Big Thief"])
        twice = upsert_block(once, ["Big Thief", "Radiohead"])
        self.assertEqual(upsert_block(twice, ["Big Thief", "Radiohead"]), twice)
        self.assertEqual([a.name for a in parse_artists(twice)], ["Taylor Swift", "Big Thief", "Radiohead"])

    def test_keeps_content_after_block(self) -> None:
        text = "[shared]\nSufjan Stevens\n" + upsert_block("", ["Big Thief"]) + "[shared]\nThe National\n"
        out = upsert_block(text, ["Radiohead"])
        names = [a.name for a in parse_artists(out)]
        self.assertEqual(names, ["Sufjan Stevens", "Radiohead", "The National"])


class TestGeo(unittest.TestCase):
    def test_nyc_to_boston(self) -> None:
        d = haversine_km(40.7128, -74.0060, 42.3601, -71.0589)
        self.assertAlmostEqual(d, 306, delta=5)

    def test_same_point_zero(self) -> None:
        self.assertEqual(haversine_km(10, 20, 10, 20), 0)


class TestMatching(unittest.TestCase):
    def test_normalize(self) -> None:
        self.assertEqual(normalize("The National!"), "the national")
        self.assertEqual(normalize("Simon & Garfunkel"), "simon and garfunkel")

    def test_matches(self) -> None:
        self.assertTrue(names_match("The National", "National"))
        self.assertTrue(names_match("Phoebe Bridgers", "phoebe bridgers"))
        self.assertFalse(names_match("Big Thief", "Taylor Swift"))


if __name__ == "__main__":
    unittest.main()
