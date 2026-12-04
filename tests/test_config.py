from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from concert_discovery.config import load_config

BASE = """
[home]
lat = 40.7128
lon = -74.0060
label = "placeholder"
timezone = "America/New_York"

[search]
radius_km = 100
window_days = 120
"""

LOCAL = """
[home]
lat = 40.7128
lon = -74.0060
label = "New York, NY"
"""


class TestTravel(unittest.TestCase):
    def test_parses_travel_places_with_radius_fallback(self) -> None:
        text = BASE + """
[[travel]]
lat = 39.9526
lon = -75.1652
label = "Philadelphia, PA"
radius_km = 60

[[travel]]
lat = 42.6526
lon = -73.7562
label = "Albany, NY"
"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text(text, encoding="utf-8")
            cfg = load_config(str(path))
        self.assertEqual([p.label for p in cfg.travel], ["Philadelphia, PA", "Albany, NY"])
        self.assertEqual(cfg.travel[0].radius_km, 60)
        self.assertIsNone(cfg.travel[1].radius_km)
        self.assertEqual(cfg.travel[1].timezone, "America/New_York")

    def test_travel_requires_coordinates(self) -> None:
        text = BASE + '\n[[travel]]\nlabel = "Nowhere"\n'
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text(text, encoding="utf-8")
            with self.assertRaises(ValueError):
                load_config(str(path))


class TestLocalOverride(unittest.TestCase):
    def test_local_deep_merge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "config.toml"
            base.write_text(BASE, encoding="utf-8")
            (Path(tmp) / "config.local.toml").write_text(LOCAL, encoding="utf-8")

            cfg = load_config(str(base))
            self.assertEqual(cfg.home.label, "New York, NY")
            self.assertIn("concert-discovery", cfg.user_agent)
            self.assertAlmostEqual(cfg.home.lat, 40.7128)
            # untouched keys survive the merge
            self.assertEqual(cfg.search.radius_km, 100)

    def test_include_local_false_uses_base(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "config.toml"
            base.write_text(BASE, encoding="utf-8")
            (Path(tmp) / "config.local.toml").write_text(LOCAL, encoding="utf-8")

            cfg = load_config(str(base), include_local=False)
            self.assertEqual(cfg.home.label, "placeholder")


class TestCacheConfig(unittest.TestCase):
    def test_default_response_ttl_is_one_hour(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text(BASE, encoding="utf-8")
            cfg = load_config(str(path))
        self.assertEqual(cfg.cache_ttl_seconds, 3600)

    def test_response_ttl_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text(BASE + "\n[cache]\nttl_seconds = 60\n", encoding="utf-8")
            cfg = load_config(str(path))
        self.assertEqual(cfg.cache_ttl_seconds, 60)


if __name__ == "__main__":
    unittest.main()
