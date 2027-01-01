from __future__ import annotations

import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr
from datetime import UTC, datetime
from pathlib import Path

from concert_discovery.__main__ import main
from concert_discovery.config import Home
from concert_discovery.models import Event
from concert_discovery.render import render_ics, render_markdown


def make_cfg():
    from concert_discovery.config import Config, Search

    return Config(
        home=Home(lat=40.7128, lon=-74.0060, label="NYC", timezone="America/New_York"),
        search=Search(radius_km=100, window_days=120),
    )


NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class TestRender(unittest.TestCase):
    def test_markdown_and_ics(self) -> None:
        cfg = make_cfg()
        events = [
            Event(
                artist="Big Thief",
                event_name="Big Thief",
                start=NOW,
                venue="Bowery Ballroom",
                city="New York",
                region="NY",
                latitude=40.7204,
                longitude=-73.9936,
                url="https://example.com/x",
                source="fixture",
            )
        ]
        md = render_markdown(events, cfg, now=NOW, provider="fixture")
        self.assertIn("# Concerts near NYC", md)
        self.assertIn("Big Thief", md)
        self.assertIn("km", md)

        ics = render_ics(events, cfg, now=NOW)
        self.assertIn("BEGIN:VCALENDAR", ics)
        self.assertIn("SUMMARY:Big Thief", ics)
        self.assertIn("DTSTART:", ics)

    def test_date_only_event_renders_tba_and_all_day_ics(self) -> None:
        cfg = make_cfg()
        event = Event(
            artist="Raynes",
            event_name="Raynes",
            start=NOW,
            venue="Bowery Ballroom",
            latitude=40.7204,
            longitude=-73.9936,
            source="feeds",
            time_known=False,
        )
        md = render_markdown([event], cfg, now=NOW, provider="feeds")
        self.assertIn("time TBA", md)
        ics = render_ics([event], cfg, now=NOW)
        self.assertIn("DTSTART;VALUE=DATE:20260101", ics)
        self.assertIn("DTEND;VALUE=DATE:20260102", ics)

    def test_comedy_event_is_labeled_and_categorized(self) -> None:
        cfg = make_cfg()
        event = Event(
            artist="Example Headliner",
            event_name="Example Headliner",
            start=NOW,
            venue="Example Comedy Club",
            latitude=40.7128,
            longitude=-74.0060,
            source="feeds",
            kind="comedy",
        )
        md = render_markdown([event], cfg, now=NOW, provider="feeds")
        self.assertIn("**Example Headliner** (comedy)", md)
        ics = render_ics([event], cfg, now=NOW)
        self.assertIn("CATEGORIES:Comedy", ics)

    def test_empty_markdown(self) -> None:
        md = render_markdown([], make_cfg(), now=NOW, provider="fixture")
        self.assertIn("No upcoming shows", md)


class TestFixtureComedians(unittest.TestCase):
    def test_comedy_fixture_only_matches_when_asked_for_comedy(self) -> None:
        from concert_discovery.providers.fixture import FixtureProvider

        provider = FixtureProvider(Path(__file__).resolve().parent.parent / "fixtures/events.json", make_cfg().home.tz)
        self.assertEqual(provider.upcoming("Example Headliner", NOW, NOW), [])
        events = provider.upcoming("Example Headliner", NOW, NOW, kind="comedy")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].kind, "comedy")
        self.assertEqual(events[0].event_name, "Example Headliner")


class TestEndToEnd(unittest.TestCase):
    def test_demo_run_writes_outputs(self) -> None:
        repo = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "fixtures").mkdir()
            (tmp_path / "fixtures" / "events.json").write_text(
                (repo / "fixtures" / "events.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            (tmp_path / "artists.txt").write_text(
                "[justin]\nPhoebe Bridgers\nBig Thief\n", encoding="utf-8"
            )
            (tmp_path / "comedians.txt").write_text(
                "[shared]\nExample Headliner\n", encoding="utf-8"
            )
            (tmp_path / "config.toml").write_text(
                """
[home]
lat = 40.7128
lon = -74.0060
label = "NYC"
timezone = "America/New_York"

[search]
radius_km = 100
window_days = 120

[files]
artists = "artists.txt"
comedians = "comedians.txt"
out_dir = "out"
cache_dir = "cache"
fixtures = "fixtures/events.json"
""",
                encoding="utf-8",
            )
            cwd = os.getcwd()
            os.chdir(tmp)
            try:
                stderr = io.StringIO()
                with redirect_stderr(stderr):
                    code = main(["--demo"])
            finally:
                os.chdir(cwd)
            self.assertEqual(code, 0)
            self.assertRegex(stderr.getvalue(), r"timing: total: [\d.]+s")
            self.assertRegex(
                stderr.getvalue(), r"Phoebe Bridgers: \d+ raw result\(s\) \([\d.]+s\)"
            )
            out = tmp_path / "out"
            md_files = list(out.glob("digest-*.md"))
            self.assertEqual(len(md_files), 1)
            text = md_files[0].read_text(encoding="utf-8")
            self.assertIn("Phoebe Bridgers", text)
            self.assertIn("Big Thief", text)
            # Comedy fixtures match the curated comedians list, not artists.txt.
            self.assertIn("Example Headliner", text)
            self.assertIn("(comedy)", text)
            # Taylor Swift is ~306 km away, so the demo must exclude her.
            self.assertNotIn("Taylor Swift", text)
            ics = (out / "concerts.ics").read_text(encoding="utf-8")
            self.assertIn("CATEGORIES:Comedy", ics)


if __name__ == "__main__":
    unittest.main()
