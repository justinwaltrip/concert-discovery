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
lat = 40.4406
lon = -79.9959
label = "Pittsburgh, PA"
"""


class TestTravel(unittest.TestCase):
    def test_parses_travel_places_with_radius_fallback(self) -> None:
        text = BASE + """
[[travel]]
lat = 41.4993
lon = -81.6944
label = "Cleveland, OH"
radius_km = 60

[[travel]]
lat = 40.2732
lon = -76.8867
label = "Harrisburg, PA"
"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text(text, encoding="utf-8")
            cfg = load_config(str(path))
        self.assertEqual([p.label for p in cfg.travel], ["Cleveland, OH", "Harrisburg, PA"])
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
            self.assertEqual(cfg.home.label, "Pittsburgh, PA")
            self.assertIn("concert-discovery", cfg.user_agent)
            self.assertAlmostEqual(cfg.home.lat, 40.4406)
            # untouched keys survive the merge
            self.assertEqual(cfg.search.radius_km, 100)

    def test_include_local_false_uses_base(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "config.toml"
            base.write_text(BASE, encoding="utf-8")
            (Path(tmp) / "config.local.toml").write_text(LOCAL, encoding="utf-8")

            cfg = load_config(str(base), include_local=False)
            self.assertEqual(cfg.home.label, "placeholder")


if __name__ == "__main__":
    unittest.main()
