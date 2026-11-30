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


class TestLocalOverride(unittest.TestCase):
    def test_local_deep_merge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "config.toml"
            base.write_text(BASE, encoding="utf-8")
            (Path(tmp) / "config.local.toml").write_text(LOCAL, encoding="utf-8")

            cfg = load_config(str(base))
            self.assertEqual(cfg.home.label, "Pittsburgh, PA")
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
