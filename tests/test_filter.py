from __future__ import annotations

import unittest
from datetime import UTC, datetime, timedelta

from concert_discovery.config import Home, Place
from concert_discovery.filter import select_events
from concert_discovery.models import Event

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
HOME = Home(lat=40.7128, lon=-74.0060, label="NYC", timezone="America/New_York")


def ev(artist: str, days: int, lat: float | None, lon: float | None, venue: str = "V") -> Event:
    return Event(
        artist=artist,
        event_name=artist,
        start=NOW + timedelta(days=days),
        venue=venue,
        latitude=lat,
        longitude=lon,
        source="test",
    )


class TestFilter(unittest.TestCase):
    def test_radius_and_window(self) -> None:
        events = [
            ev("Near", 5, 40.7195, -73.9474),          # ~5 km, in window
            ev("Far", 5, 42.3601, -71.0589),            # ~306 km, too far
            ev("Past", -3, 40.7195, -73.9474),          # outside window
            ev("Future", 400, 40.7195, -73.9474),       # outside window
        ]
        selected = select_events(events, HOME, now=NOW, radius_km=100, window_days=120)
        self.assertEqual([e.artist for e in selected], ["Near"])

    def test_unknown_location_kept_unless_strict(self) -> None:
        events = [ev("Mystery", 10, None, None)]
        kept = select_events(events, HOME, now=NOW, radius_km=100, window_days=120)
        self.assertEqual(len(kept), 1)
        dropped = select_events(
            events, HOME, now=NOW, radius_km=100, window_days=120, strict_location=True
        )
        self.assertEqual(dropped, [])

    def test_travel_place_extends_reach(self) -> None:
        cleveland = Place(lat=41.4993, lon=-81.6944, label="Cleveland")
        events = [ev("Travel Show", 10, 41.5050, -81.6950)]
        local = select_events(events, HOME, now=NOW, radius_km=100, window_days=120)
        self.assertEqual(local, [])
        kept = select_events(
            events, HOME, now=NOW, radius_km=100, window_days=120, travel=[cleveland]
        )
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0].near_label, "Cleveland")
        self.assertLess(kept[0].near_km, 5)
        self.assertEqual(kept[0].distance_km(HOME.point) > 600, True)

    def test_per_place_radius_override(self) -> None:
        cleveland = Place(lat=41.4993, lon=-81.6944, label="Cleveland", radius_km=1)
        events = [ev("Just Outside", 10, 41.5300, -81.6944)]
        kept = select_events(
            events, HOME, now=NOW, radius_km=100, window_days=120, travel=[cleveland]
        )
        self.assertEqual(kept, [])

    def test_dedupe_and_sort(self) -> None:
        events = [
            ev("A", 10, 40.7, -74.0, "Venue"),
            ev("A", 10, 40.7, -74.0, "Venue"),
            ev("B", 2, 40.7, -74.0, "Venue"),
        ]
        selected = select_events(events, HOME, now=NOW, radius_km=100, window_days=120)
        self.assertEqual([e.artist for e in selected], ["B", "A"])


if __name__ == "__main__":
    unittest.main()
