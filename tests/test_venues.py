from __future__ import annotations

import html
import json
import tempfile
import unittest
import urllib.parse
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from concert_discovery.http import HTTPError
from concert_discovery.providers.feeds import FeedsProvider, _date_in_path, parse_wp_title
from concert_discovery.venues import Venue, parse_venues

TZ = ZoneInfo("America/New_York")
START = datetime(2026, 11, 29, tzinfo=UTC)
END = datetime(2027, 6, 1, tzinfo=UTC)

WP_POSTS_VENUE = Venue(
    "Bowery Ballroom",
    "wp-posts",
    "https://www.boweryballroom.com",
    40.7204,
    -73.9936,
)
PROMOWEST_VENUE = Venue(
    "PromoWest Room",
    "promowest",
    "https://promowestlive.com/api/events?venue=test-room",
    40.7128,
    -74.0060,
)


def wp_payload(*titles: str) -> list[dict]:
    return [{"title": {"rendered": t}, "link": "https://example.com/x"} for t in titles]


class TestParseVenues(unittest.TestCase):
    def test_parses_comments_and_coordinates(self) -> None:
        text = """
        # comment
        Bowery Ballroom | wp-posts | https://www.boweryballroom.com | 40.7204,-73.9936
        PromoWest Room | promowest | https://promowestlive.com/api/events?venue=test-room
        """
        venues = parse_venues(text)
        self.assertEqual([v.name for v in venues], ["Bowery Ballroom", "PromoWest Room"])
        self.assertEqual(venues[0].latitude, 40.7204)
        self.assertIsNone(venues[1].latitude)

    def test_rejects_unknown_adapter(self) -> None:
        with self.assertRaises(ValueError):
            parse_venues("X | podcast | https://example.com")

    def test_rejects_short_line(self) -> None:
        with self.assertRaises(ValueError):
            parse_venues("X | wp-posts")

    def test_parses_optional_kind(self) -> None:
        text = """
        Music Room | tribe | https://music.test/events | 40.7128,-74.0060
        Example Comedy Club | tribe | https://comedy.test/events | 40.7128,-74.0060 | comedy
        Comedy No Coords | tribe | https://comedy.test/events | | comedy
        """
        venues = parse_venues(text)
        self.assertEqual([v.kind for v in venues], ["music", "comedy", "comedy"])
        self.assertEqual(venues[1].name, "Example Comedy Club")
        self.assertIsNone(venues[2].latitude)

    def test_rejects_unknown_kind(self) -> None:
        with self.assertRaises(ValueError):
            parse_venues("X | tribe | https://example.com | 40.7,-74.0 | theatre")


class TestDateInPath(unittest.TestCase):
    def test_single_digit_month_and_day(self) -> None:
        # Spirit's sitemap uses /2027/1/13/ (no zero-padding); requiring
        # two digits silently dropped every such event.
        self.assertEqual(
            _date_in_path("https://venue.test/calendar/2027/1/13/second-groove"),
            date(2027, 1, 13),
        )
        self.assertEqual(
            _date_in_path("https://venue.test/calendar/2027/12/31/nye"),
            date(2027, 12, 31),
        )
        self.assertIsNone(_date_in_path("https://venue.test/events/undated"))


class TestWpPosts(unittest.TestCase):
    def test_title_parse(self) -> None:
        name, start = parse_wp_title("Raynes  ∙  February 20, 2027", TZ)
        self.assertEqual(name, "Raynes")
        self.assertEqual((start.year, start.month, start.day, start.hour), (2027, 2, 20, 20))
        self.assertEqual(start.tzinfo, TZ)

    def test_title_without_separator(self) -> None:
        self.assertIsNone(parse_wp_title("Bar Bingo", TZ))

    def test_provider_matches_artist(self) -> None:
        calls = []

        def fake_get(url, params):
            calls.append((url, params))
            if params["page"] == 1:
                return wp_payload(
                    "Raynes  ∙  February 20, 2027",
                    "Late Night Happy Hour  ∙  November 28, 2026",
                )
            return []

        provider = FeedsProvider([WP_POSTS_VENUE], TZ, get=fake_get)
        events = provider.upcoming("Raynes", START, END)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].venue, "Bowery Ballroom")
        self.assertEqual(events[0].latitude, 40.7204)
        self.assertFalse(events[0].time_known)  # WP posts carry a date only
        self.assertEqual(events[0].near_km, None)  # set later by the radius filter
        # One page fetch: a short page ends pagination.
        self.assertEqual(len(calls), 1)

    def test_tribute_event_is_rejected(self) -> None:
        def fake_get(url, params):
            return wp_payload("Call It Off – Taylor Swift Punk Rock Cover Band  ∙  March 22, 2027")

        provider = FeedsProvider([WP_POSTS_VENUE], TZ, get=fake_get)
        self.assertEqual(provider.upcoming("Taylor Swift", START, END), [])


class TestComedians(unittest.TestCase):
    def test_comedian_matches_title_at_comedy_venue(self) -> None:
        comedy = Venue(
            "Example Comedy Club",
            "tribe",
            "https://comedy.test/wp-json/tribe/events/v1/events",
            40.7128,
            -74.0060,
            kind="comedy",
        )
        calls = []

        def fake_get(url, params):
            calls.append((url, dict(params)))
            return {
                "events": [
                    {
                        "title": "Joe Bartnick & Friends",
                        "start_date": "2027-02-20 20:00:00",
                        "all_day": False,
                        "url": "https://comedy.test/event/joe/",
                    },
                    {
                        "title": "Improv Jam",
                        "start_date": "2027-03-01 19:30:00",
                        "all_day": False,
                    },
                    {
                        "title": "Joe Bartnick Late",
                        "start_date": "2027-07-01 20:00:00",
                        "all_day": False,
                    },
                ],
                "total_pages": 1,
            }

        provider = FeedsProvider([comedy], TZ, get=fake_get)
        events = provider.upcoming("Joe Bartnick", START, END, kind="comedy")
        self.assertEqual([e.event_name for e in events], ["Joe Bartnick & Friends"])
        self.assertEqual(events[0].artist, "Joe Bartnick")
        self.assertEqual(events[0].kind, "comedy")
        self.assertEqual(events[0].venue, "Example Comedy Club")
        self.assertEqual(events[0].latitude, 40.7128)
        self.assertEqual(events[0].url, "https://comedy.test/event/joe/")
        # The comedy venue is skipped for music-artist matching, and the
        # calendar is fetched only once per run.
        self.assertEqual(provider.upcoming("Joe Bartnick", START, END), [])
        self.assertEqual(provider.upcoming("Big Thief", START, END), [])
        self.assertEqual(len(calls), 1)

    def test_comedian_matches_show_at_music_or_theater_venue(self) -> None:
        music = Venue(
            "Music Room",
            "tribe",
            "https://music.test/wp-json/tribe/events/v1/events",
            40.7128,
            -74.0060,
        )

        def fake_get(url, params):
            return {
                "events": [
                    {"title": "John Mulaney: Live", "start_date": "2027-02-20 20:00:00"},
                    {"title": "Big Thief", "start_date": "2027-02-20 20:00:00"},
                ],
                "total_pages": 1,
            }

        provider = FeedsProvider([music], TZ, get=fake_get)
        comedy_events = provider.upcoming("John Mulaney", START, END, kind="comedy")
        self.assertEqual(len(comedy_events), 1)
        self.assertEqual(comedy_events[0].kind, "comedy")
        music_events = provider.upcoming("Big Thief", START, END, kind="music")
        self.assertEqual(len(music_events), 1)
        self.assertEqual(music_events[0].kind, "music")

    def test_item_venue_keeps_comedy_kind(self) -> None:
        comedy = Venue(
            "Comedy Hall",
            "rss",
            "https://comedy.test/events/rss",
            40.7128,
            -74.0060,
            kind="comedy",
        )
        feed = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0" xmlns:ev="http://purl.org/rss/1.0/modules/event/">
  <channel>
    <item>
      <title>House Showcase</title>
      <link>https://comedy.test/events/showcase</link>
      <ev:startdate>2027-02-16T20:00:00Z</ev:startdate>
      <ev:location>Comedy Hall Annex</ev:location>
    </item>
  </channel>
</rss>"""
        provider = FeedsProvider([comedy], TZ, fetch_text=lambda url: feed)
        # Sub-room keeps the row's comedy kind, so music matching still skips it.
        self.assertEqual(provider.upcoming("House Showcase", START, END), [])
        events = provider.upcoming("House Showcase", START, END, kind="comedy")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].venue, "Comedy Hall Annex")
        self.assertEqual(events[0].kind, "comedy")

    def test_tribute_comedian_title_is_rejected(self) -> None:
        comedy = Venue(
            "Example Comedy Club",
            "tribe",
            "https://comedy.test/wp-json/tribe/events/v1/events",
            40.7128,
            -74.0060,
            kind="comedy",
        )

        def fake_get(url, params):
            return {
                "events": [
                    {
                        "title": "A Tribute to John Mulaney",
                        "start_date": "2027-02-20 20:00:00",
                    }
                ],
                "total_pages": 1,
            }

        provider = FeedsProvider([comedy], TZ, get=fake_get)
        self.assertEqual(
            provider.upcoming("John Mulaney", START, END, kind="comedy"), []
        )


class TestPromowest(unittest.TestCase):
    def test_provider_parses_and_keeps_venue_filter(self) -> None:
        calls = []

        def fake_get(url, params):
            calls.append((url, dict(params)))
            return {
                "current_page": params["page"],
                "per_page": 15,
                "data": [
                    {
                        "headline": "Big Thief",
                        "date": "2027-05-22",
                        "time_show": "2027-05-22 20:00:00",
                        "tickets_url": "https://www.axs.com/event/1",
                    },
                    {
                        "headline": "TINASHE",
                        "date": "2027-01-10",
                        "time_show": "2027-01-10 19:00:00",
                    },
                ],
            }

        provider = FeedsProvider([PROMOWEST_VENUE], TZ, get=fake_get)
        self.assertEqual(provider.upcoming("Ashe", START, END), [])

        events = provider.upcoming("Big Thief", START, END)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].start.month, 5)
        self.assertEqual(events[0].url, "https://www.axs.com/event/1")
        # The provider scans once per run and preserves the venue filter.
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], "https://promowestlive.com/api/events")
        self.assertEqual(calls[0][1]["venue"], "test-room")

    def test_rate_limit_error_is_non_fatal(self) -> None:
        def fake_get(url, params):
            raise RuntimeError("boom")

        provider = FeedsProvider([PROMOWEST_VENUE], TZ, get=fake_get)
        with self.assertRaises(RuntimeError):
            provider.upcoming("Big Thief", START, END)


if __name__ == "__main__":
    unittest.main()


SITEMAP_VENUE = Venue(
    "NYC Test Hall", "jsonld-sitemap", "https://venue.test/sitemap.xml", 40.7128, -74.0060
)
LISTING_VENUE = Venue(
    "NYC Test Room", "jsonld-listing", "https://venue.test/", 40.7128, -74.0060
)

SITEMAP = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://venue.test/events/new</loc><lastmod>2026-11-20</lastmod></url>
  <url><loc>https://venue.test/events/stale</loc><lastmod>2020-01-01</lastmod></url>
</urlset>"""


def ld_page(name: str, start: str, *, venue: str = "NYC Test Hall") -> str:
    return (
        '<html><script type="application/ld+json">'
        + json.dumps(
            {
                "@context": "http://schema.org",
                "@type": "Event",
                "name": name,
                "startDate": start,
                "offers": {"url": "https://tix.example/1"},
                "location": {"name": venue},
            }
        )
        + "</script></html>"
    )


class TestJsonLdSitemap(unittest.TestCase):
    def test_fetches_recent_pages_and_parses_events(self) -> None:
        calls = []

        def fake_text(url):
            calls.append(url)
            if url.endswith("sitemap.xml"):
                return SITEMAP
            return ld_page("Big Thief — NYC Test Hall", "2027-02-16T20:00:00-0500")

        provider = FeedsProvider(
            [SITEMAP_VENUE], TZ, fetch_text=fake_text, now=START, workers=1
        )
        events = provider.upcoming("Big Thief", START, END)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_name, "Big Thief")  # site suffix stripped
        self.assertTrue(events[0].time_known)
        self.assertEqual(events[0].url, "https://tix.example/1")
        self.assertEqual(calls, ["https://venue.test/sitemap.xml", "https://venue.test/events/new"])

    def test_date_only_start_is_tba(self) -> None:
        def fake_text(url):
            if url.endswith("sitemap.xml"):
                return SITEMAP
            return ld_page("Big Thief", "2027-03-21")

        provider = FeedsProvider([SITEMAP_VENUE], TZ, fetch_text=fake_text, now=START, workers=1)
        events = provider.upcoming("Big Thief", START, END)
        self.assertEqual(len(events), 1)
        self.assertFalse(events[0].time_known)
        self.assertEqual(events[0].start.hour, 20)

    def test_sitemap_index_follows_event_child(self) -> None:
        index = """<?xml version="1.0"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <sitemap><loc>https://venue.test/pages-sitemap.xml</loc></sitemap>
  <sitemap><loc>https://venue.test/event-pages-sitemap.xml</loc></sitemap>
</sitemapindex>"""

        def fake_text(url):
            if url == "https://venue.test/sitemap.xml":
                return index
            if url == "https://venue.test/event-pages-sitemap.xml":
                return SITEMAP
            return ld_page("Big Thief", "2027-02-16T20:00:00-0500")

        provider = FeedsProvider([SITEMAP_VENUE], TZ, fetch_text=fake_text, now=START, workers=1)
        self.assertEqual(len(provider.upcoming("Big Thief", START, END)), 1)

    def test_dead_event_page_does_not_drop_the_venue(self) -> None:
        sitemap = SITEMAP.replace(
            "</urlset>",
            "  <url><loc>https://venue.test/events/gone</loc>"
            "<lastmod>2026-11-20</lastmod></url>\n</urlset>",
        )

        def fake_text(url):
            if url.endswith("sitemap.xml"):
                return sitemap
            if url.endswith("/gone"):
                raise HTTPError(404, url)
            return ld_page("Big Thief", "2027-02-16T20:00:00-0500")

        provider = FeedsProvider([SITEMAP_VENUE], TZ, fetch_text=fake_text, now=START, workers=1)
        events = provider.upcoming("Big Thief", START, END)
        self.assertEqual(len(events), 1)

    def test_dead_child_sitemap_does_not_drop_the_venue(self) -> None:
        index = """<?xml version="1.0"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <sitemap><loc>https://venue.test/events-2025-sitemap.xml</loc></sitemap>
  <sitemap><loc>https://venue.test/events-2026-sitemap.xml</loc></sitemap>
</sitemapindex>"""

        def fake_text(url):
            if url == "https://venue.test/sitemap.xml":
                return index
            if url == "https://venue.test/events-2025-sitemap.xml":
                raise HTTPError(404, url)
            if url == "https://venue.test/events-2026-sitemap.xml":
                return SITEMAP
            return ld_page("Big Thief", "2027-02-16T20:00:00-0500")

        provider = FeedsProvider([SITEMAP_VENUE], TZ, fetch_text=fake_text, now=START, workers=1)
        self.assertEqual(len(provider.upcoming("Big Thief", START, END)), 1)


class TestJsonLdListing(unittest.TestCase):
    def test_follows_event_links_only(self) -> None:
        listing = """
        <a href="/event/1/big-thief/">Big Thief</a>
        <a href="/about/">About</a>
        <a href="https://other.test/event/2/ignored/">Offsite</a>
        """

        def fake_text(url):
            if url == "https://venue.test/":
                return listing
            return ld_page("Big Thief", "2027-02-16T20:00:00-0500", venue="NYC Test Room")

        provider = FeedsProvider([LISTING_VENUE], TZ, fetch_text=fake_text, now=START, workers=1)
        events = provider.upcoming("Big Thief", START, END)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].venue, "NYC Test Room")

    def test_follows_numbered_pagination(self) -> None:
        calls = []
        venue = Venue(
            "NYC Test Room",
            "jsonld-listing",
            "https://venue.test/shows/",
            40.7128,
            -74.0060,
        )

        def fake_text(url):
            calls.append(url)
            if url == "https://venue.test/shows/":
                return (
                    '<a href="/event/1/big-thief/">Big Thief</a>'
                    '<a href="/shows/page/2/">Next</a>'
                )
            if url == "https://venue.test/shows/page/2/":
                return (
                    '<a href="/event/2/arcadian-wild/">The Arcadian Wild</a>'
                    '<a href="/shows/page/3/">Next</a>'
                )
            if url == "https://venue.test/shows/page/3/":
                return '<a href="/shows/feed/">Feed</a>'
            if url == "https://venue.test/event/1/big-thief/":
                return ld_page("Big Thief", "2027-02-16T20:00:00-0500", venue="NYC Test Room")
            if url == "https://venue.test/event/2/arcadian-wild/":
                return ld_page(
                    "The Arcadian Wild", "2027-03-09T20:00:00-0500", venue="NYC Test Room"
                )
            return ""

        provider = FeedsProvider([venue], TZ, fetch_text=fake_text, now=START, workers=1)
        events = provider.upcoming("The Arcadian Wild", START, END)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].start.day, 9)
        # Pagination is followed, but /shows/feed/ is never treated as an event.
        self.assertIn("https://venue.test/shows/page/2/", calls)
        self.assertNotIn("https://venue.test/shows/feed/", calls)


class TestCache(unittest.TestCase):
    def _sitemap_provider(self, tmp, fake_text, **kwargs):
        return FeedsProvider(
            [SITEMAP_VENUE],
            TZ,
            fetch_text=fake_text,
            cache_dir=tmp,
            now=START,
            workers=1,
            **kwargs,
        )

    def test_second_run_uses_cached_pages(self) -> None:
        calls = []

        def fake_text(url):
            calls.append(url)
            if url.endswith("sitemap.xml"):
                return SITEMAP
            return ld_page("Big Thief", "2027-02-16T20:00:00-0500")

        with tempfile.TemporaryDirectory() as tmp:
            first = self._sitemap_provider(tmp, fake_text)
            self.assertEqual(len(first.upcoming("Big Thief", START, END)), 1)
            before = len(calls)
            second = self._sitemap_provider(tmp, fake_text)
            self.assertEqual(len(second.upcoming("Big Thief", START, END)), 1)
            # The sitemap and the event page both come from the response cache.
            self.assertEqual(len(calls) - before, 0)

    def test_refresh_bypasses_cached_responses(self) -> None:
        calls = []

        def fake_text(url):
            calls.append(url)
            if url.endswith("sitemap.xml"):
                return SITEMAP
            return ld_page("Big Thief", "2027-02-16T20:00:00-0500")

        with tempfile.TemporaryDirectory() as tmp:
            self._sitemap_provider(tmp, fake_text).upcoming("Big Thief", START, END)
            before = len(calls)
            refreshed = self._sitemap_provider(tmp, fake_text, refresh=True)
            self.assertEqual(len(refreshed.upcoming("Big Thief", START, END)), 1)
            # Both the sitemap and the parsed page are fetched again.
            self.assertEqual(len(calls) - before, 2)

    def test_expired_response_cache_refetches_listing_only(self) -> None:
        calls = []

        def fake_text(url):
            calls.append(url)
            if url.endswith("sitemap.xml"):
                return SITEMAP
            return ld_page("Big Thief", "2027-02-16T20:00:00-0500")

        with tempfile.TemporaryDirectory() as tmp:
            self._sitemap_provider(tmp, fake_text).upcoming("Big Thief", START, END)
            before = len(calls)
            expired = self._sitemap_provider(tmp, fake_text, response_ttl=0)
            self.assertEqual(len(expired.upcoming("Big Thief", START, END)), 1)
            # Parsed event nodes still have their week-long cache.
            self.assertEqual(len(calls) - before, 1)

    def test_second_render_uses_cache(self) -> None:
        calls = []

        def fake_render(url):
            calls.append(url)
            return ld_page("Big Thief", "2027-02-16T20:00:00-05:00", venue="NYC Rendered Room")

        with tempfile.TemporaryDirectory() as tmp:
            first = FeedsProvider(
                [RENDERED_LISTING], TZ, render=fake_render, cache_dir=tmp, now=START, workers=1
            )
            self.assertEqual(len(first.upcoming("Big Thief", START, END)), 1)
            before = len(calls)
            second = FeedsProvider(
                [RENDERED_LISTING], TZ, render=fake_render, cache_dir=tmp, now=START, workers=1
            )
            self.assertEqual(len(second.upcoming("Big Thief", START, END)), 1)
            self.assertEqual(len(calls) - before, 0)

    def test_second_run_caches_json_api(self) -> None:
        calls = []

        def fake_get(url, params):
            calls.append((url, dict(params or {})))
            return wp_payload("Big Thief  \u2219  February 20, 2027")

        with tempfile.TemporaryDirectory() as tmp:
            first = FeedsProvider(
                [WP_POSTS_VENUE], TZ, get=fake_get, cache_dir=tmp, now=START, workers=1
            )
            self.assertEqual(len(first.upcoming("Big Thief", START, END)), 1)
            before = len(calls)
            second = FeedsProvider(
                [WP_POSTS_VENUE], TZ, get=fake_get, cache_dir=tmp, now=START, workers=1
            )
            self.assertEqual(len(second.upcoming("Big Thief", START, END)), 1)
            self.assertEqual(len(calls) - before, 0)


class TestMrSmalls(unittest.TestCase):
    def test_parses_microdata_listing_and_strips_support(self) -> None:
        ms = Venue("Microdata Venue", "mrsmalls", "https://mrsmalls.com", 40.7128, -74.0060)
        listing = """
        <div class="date-show" itemprop="startDate" content="December 2, 2026 7:00 pm">
          Wednesday, December 02, 2026
        </div>
        <a href="https://mrsmalls.com/events/atreyu/" class="event-title">
          <h5 itemprop="name">Atreyu &#8211; The End is Not the End <br> Special Guests: Aurorawave</h5>
        </a>
        """
        provider = FeedsProvider(
            [ms], TZ, fetch_text=lambda url: listing, now=START, workers=1
        )
        events = provider.upcoming("Atreyu", START, END)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_name, "Atreyu – The End is Not the End")
        self.assertEqual(events[0].start.hour, 19)
        self.assertEqual(events[0].url, "https://mrsmalls.com/events/atreyu/")


TRIBE = Venue(
    "NYC Test Room",
    "tribe",
    "https://venue.test/wp-json/tribe/events/v1/events",
    40.7128,
    -74.0060,
)
SQUARESPACE = Venue(
    "NYC Test Venue",
    "squarespace",
    "https://venue.test/events",
    40.7128,
    -74.0060,
)


class TestTribe(unittest.TestCase):
    def test_parses_title_time_and_pagination(self) -> None:
        calls = []

        def fake_get(url, params):
            calls.append((url, dict(params)))
            if params["page"] == 1:
                return {
                    "events": [
                        {
                            "title": "Raynes &#8211; Live",
                            "start_date": "2027-02-20 20:00:00",
                            "all_day": False,
                            "url": "https://venue.test/event/raynes/",
                        },
                        {
                            "title": "TINASHE",
                            "start_date": "2027-01-10 19:00:00",
                            "all_day": False,
                        },
                    ],
                    "total_pages": 1,
                }
            return {"events": [], "total_pages": 1}

        provider = FeedsProvider([TRIBE], TZ, get=fake_get)
        self.assertEqual(provider.upcoming("Ashe", START, END), [])
        events = provider.upcoming("Raynes", START, END)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_name, "Raynes – Live")
        self.assertEqual(
            (events[0].start.year, events[0].start.month, events[0].start.day, events[0].start.hour),
            (2027, 2, 20, 20),
        )
        self.assertTrue(events[0].time_known)
        self.assertEqual(events[0].url, "https://venue.test/event/raynes/")
        self.assertEqual(calls[0][0], "https://venue.test/wp-json/tribe/events/v1/events")
        self.assertEqual(calls[0][1]["per_page"], "100")

    def test_all_day_event_is_time_tba(self) -> None:
        def fake_get(url, params):
            return {
                "events": [
                    {
                        "title": "Raynes",
                        "start_date": "2027-02-20 00:00:00",
                        "all_day": True,
                    }
                ],
                "total_pages": 1,
            }

        provider = FeedsProvider([TRIBE], TZ, get=fake_get)
        events = provider.upcoming("Raynes", START, END)
        self.assertEqual(len(events), 1)
        self.assertFalse(events[0].time_known)
        self.assertEqual(events[0].start.hour, 20)


class TestSquarespace(unittest.TestCase):
    def test_parses_upcoming_items_and_absolute_urls(self) -> None:
        calls = []

        def fake_get(url, params):
            calls.append((url, dict(params)))
            return {
                "upcoming": [
                    {
                        "title": "Raynes",
                        "startDate": 1800000000000,
                        "fullUrl": "/events/raynes",
                    },
                    {"title": "HOLIDAY PHOTOS W/ SATAN", "startDate": 1795996800514},
                ]
            }

        provider = FeedsProvider([SQUARESPACE], TZ, get=fake_get)
        events = provider.upcoming("Raynes", START, END)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].venue, "NYC Test Venue")
        self.assertEqual(events[0].url, "https://venue.test/events/raynes")
        self.assertEqual(calls[0][0], "https://venue.test/events")
        self.assertEqual(calls[0][1]["format"], "json")

    def test_uses_items_collection_as_fallback(self) -> None:
        def fake_get(url, params):
            return {
                "items": [
                    {"title": "NYC Test Hall — Big Thief", "startDate": 1800000000000},
                ]
            }

        provider = FeedsProvider([SQUARESPACE], TZ, get=fake_get)
        events = provider.upcoming("Big Thief", START, END)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_name, "NYC Test Hall — Big Thief")


RSS_VENUE = Venue(
    "NYC RSS Arena",
    "rss",
    "https://venue.test/events/rss",
    40.7128,
    -74.0060,
)

CARBONHOUSE_RSS = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"
    xmlns:dc="http://purl.org/dc/elements/1.1/"
    xmlns:ev="http://purl.org/rss/1.0/modules/event/">
  <channel>
    <item>
      <title>Big Thief</title>
      <link>https://venue.test/events/detail/big-thief</link>
      <dc:date>2027-02-16T20:00:00Z</dc:date>
      <ev:startdate>2027-02-16T20:00:00Z</ev:startdate>
      <ev:location>NYC RSS Arena</ev:location>
    </item>
  </channel>
</rss>"""

TRUST_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <item>
      <title>Queens of the Stone Age</title>
      <link>https://venue.test/production/1/queens</link>
      <date>Fri, May 21, 2027</date>
      <time>7:00PM</time>
      <datetime>Fri, May 21, 2027, 7:00PM</datetime>
      <venue>NYC Test Opera House</venue>
    </item>
    <item>
      <title>Brit Floyd</title>
      <link>https://venue.test/production/2/brit-floyd</link>
      <date>Sun, April 18, 2027</date>
      <time>8:00PM</time>
      <venue>NYC Test Playhouse</venue>
    </item>
  </channel>
</rss>"""


class TestRss(unittest.TestCase):
    def test_parses_carbonhouse_startdate_and_location(self) -> None:
        provider = FeedsProvider([RSS_VENUE], TZ, fetch_text=lambda url: CARBONHOUSE_RSS)
        events = provider.upcoming("Big Thief", START, END)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].start.hour, 20)  # kept in UTC until render
        self.assertEqual(events[0].venue, "NYC RSS Arena")
        self.assertTrue(events[0].time_known)

    def test_parses_trust_datetime_and_uses_item_venue_name(self) -> None:
        provider = FeedsProvider([RSS_VENUE], TZ, fetch_text=lambda url: TRUST_RSS)
        events = provider.upcoming("Queens of the Stone Age", START, END)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].venue, "NYC Test Opera House")
        self.assertEqual(events[0].start.hour, 19)
        self.assertTrue(events[0].time_known)

        brit = provider.upcoming("Brit Floyd", START, END)[0]
        self.assertEqual(brit.venue, "NYC Test Playhouse")
        self.assertEqual(brit.start.hour, 20)

    def test_rss_rendered_unwraps_chrome_xml_view(self) -> None:
        rendered = (
            "<html><body><pre style='white-space: pre-wrap;'>"
            + html.escape(CARBONHOUSE_RSS)
            + "</pre></body></html>"
        )
        venue = Venue("NYC RSS Arena", "rss-rendered", "https://venue.test/events/rss", 40.7128, -74.0060)
        provider = FeedsProvider([venue], TZ, render=lambda url: rendered, now=START, workers=1)
        events = provider.upcoming("Big Thief", START, END)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].venue, "NYC RSS Arena")


RENDERED_LISTING = Venue(
    "NYC Rendered Room",
    "jsonld-rendered",
    "https://venue.test/shows/",
    40.7128,
    -74.0060,
)
RENDERED_CALENDAR = Venue(
    "NYC Calendar Room",
    "calendar-rendered",
    "https://venue.test/calendar",
    40.7128,
    -74.0060,
)


class TestJsonLdRendered(unittest.TestCase):
    def test_parses_events_embedded_in_rendered_listing(self) -> None:
        def fake_render(url):
            self.assertEqual(url, "https://venue.test/shows/")
            return ld_page("Big Thief", "2027-02-16T20:00:00-05:00", venue="NYC Rendered Room")

        provider = FeedsProvider([RENDERED_LISTING], TZ, render=fake_render, now=START, workers=1)
        events = provider.upcoming("Big Thief", START, END)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].venue, "NYC Rendered Room")

    def test_follows_cross_host_ticket_links_but_not_ticketmaster(self) -> None:
        listing = """
        <a href="https://tickets.example.org/event/big-thief-abc">Big Thief</a>
        <a href="https://www.ticketmaster.com/big-thief/event/123">TM</a>
        """
        calls = []

        def fake_render(url):
            calls.append(url)
            if url == "https://venue.test/shows/":
                return listing
            return ld_page("Big Thief", "2027-02-16T20:00:00-05:00")

        def fake_text(url):
            calls.append(url)
            return ld_page("Big Thief", "2027-02-16T20:00:00-05:00", venue="NYC Rendered Room")

        provider = FeedsProvider(
            [RENDERED_LISTING],
            TZ,
            render=fake_render,
            fetch_text=fake_text,
            now=START,
            workers=1,
        )
        events = provider.upcoming("Big Thief", START, END)
        self.assertEqual(len(events), 1)
        self.assertIn("https://tickets.example.org/event/big-thief-abc", calls)
        self.assertFalse(any("ticketmaster.com" in c for c in calls))

    def test_falls_back_to_rendering_event_page(self) -> None:
        listing = '<a href="/events/big-thief/">Big Thief</a>'
        calls = []

        def fake_render(url):
            calls.append(url)
            if url == "https://venue.test/shows/":
                return listing
            return ld_page("Big Thief", "2027-02-16T20:00:00-05:00")

        def fake_text(url):
            calls.append(url)
            return "<html>challenge</html>"

        provider = FeedsProvider(
            [RENDERED_LISTING],
            TZ,
            render=fake_render,
            fetch_text=fake_text,
            now=START,
            workers=1,
        )
        events = provider.upcoming("Big Thief", START, END)
        self.assertEqual(len(events), 1)
        self.assertIn("https://venue.test/events/big-thief/", calls)

    def test_utc_suffix_date_is_tba(self) -> None:
        def fake_render(url):
            return ld_page("Big Thief", "2027-02-18UTC")

        provider = FeedsProvider([RENDERED_LISTING], TZ, render=fake_render, now=START, workers=1)
        events = provider.upcoming("Big Thief", START, END)
        self.assertEqual(len(events), 1)
        self.assertFalse(events[0].time_known)
        self.assertEqual(events[0].start.day, 18)


class TestCalendarRendered(unittest.TestCase):
    def test_parses_dated_anchor_cards(self) -> None:
        calendar = """
        <a href="https://venue.test/events/firehouse/" title="Firehouse - Thu, February 18, 2027">
          <h3>Firehouse - Thu, February 18, 2027</h3>
        </a>
        <a href="https://venue.test/tickets/" title="Tickets">Tickets</a>
        """

        provider = FeedsProvider(
            [RENDERED_CALENDAR], TZ, render=lambda url: calendar, now=START, workers=1
        )
        events = provider.upcoming("Firehouse", START, END)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].venue, "NYC Calendar Room")
        self.assertFalse(events[0].time_known)
        self.assertEqual(events[0].start.month, 2)
        self.assertEqual(events[0].start.day, 18)


CAPA_VENUE = Venue(
    "NYC CAPA Hall",
    "capa",
    "https://venue.test/wp-json/wp/v2/tessi_production",
    40.7128,
    -74.0060,
)


def capa_item(title: str, body: str, link: str = "https://venue.test/productions/big-thief/"):
    return {
        "title": {"rendered": title},
        "link": link,
        "content": {"rendered": body},
    }


class TestCapa(unittest.TestCase):
    def test_parses_date_time_and_room_from_body(self) -> None:
        calls = []

        def fake_get(url, params):
            calls.append((url, dict(params)))
            if params["page"] == 1:
                return [
                    capa_item(
                        "Big Thief",
                        "<p>Thursday, May 6, 2027 | 7:00 PM</p>"
                        '<h3 class="elementor-heading-title">NYC Test Theatre</h3>',
                    )
                ]
            return []

        provider = FeedsProvider([CAPA_VENUE], TZ, get=fake_get, now=START, workers=1)
        events = provider.upcoming("Big Thief", START, END)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_name, "Big Thief")
        self.assertEqual(events[0].venue, "NYC Test Theatre")
        self.assertTrue(events[0].time_known)
        self.assertEqual(
            (events[0].start.year, events[0].start.month, events[0].start.day, events[0].start.hour),
            (2027, 5, 6, 19),
        )
        self.assertEqual(calls[0][0], "https://venue.test/wp-json/wp/v2/tessi_production")
        self.assertEqual(calls[0][1]["per_page"], "25")

    def test_date_without_time_is_tba_and_falls_back_to_venue(self) -> None:
        def fake_get(url, params):
            return [capa_item("Big Thief", "<p>Saturday, March 6, 2027</p>")]

        provider = FeedsProvider([CAPA_VENUE], TZ, get=fake_get, now=START, workers=1)
        events = provider.upcoming("Big Thief", START, END)
        self.assertEqual(len(events), 1)
        self.assertFalse(events[0].time_known)
        self.assertEqual(events[0].start.hour, 20)
        self.assertEqual(events[0].venue, "NYC CAPA Hall")

    def test_skips_unparseable_date_text(self) -> None:
        def fake_get(url, params):
            return [
                capa_item(
                    "Big Thief",
                    "<p>Blursday, May 99, 2027 | 7:00 PM</p>"
                    "<p>Saturday, May 8, 2027 | 8:00 PM</p>",
                )
            ]

        provider = FeedsProvider([CAPA_VENUE], TZ, get=fake_get, now=START, workers=1)
        events = provider.upcoming("Big Thief", START, END)
        self.assertEqual(len(events), 1)
        self.assertEqual((events[0].start.month, events[0].start.day), (5, 8))

    def test_parsed_shows_cached_for_response_ttl(self) -> None:
        calls = []

        def fake_get(url, params):
            calls.append(params["page"])
            if params["page"] == 1:
                return [
                    capa_item(
                        "Big Thief",
                        "<p>Thursday, May 6, 2027 | 7:00 PM</p>",
                    )
                ]
            return []

        with tempfile.TemporaryDirectory() as tmp:
            provider = FeedsProvider(
                [CAPA_VENUE], TZ, get=fake_get, now=START, workers=1, cache_dir=tmp
            )
            self.assertEqual(len(provider.upcoming("Big Thief", START, END)), 1)
            self.assertTrue(calls)

            def forbidden_get(url, params):
                raise AssertionError("parsed cache hit should not fetch")

            cached = FeedsProvider(
                [CAPA_VENUE], TZ, get=forbidden_get, now=START, workers=1, cache_dir=tmp
            )
            events = cached.upcoming("Big Thief", START, END)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].venue, "NYC CAPA Hall")
            self.assertTrue(events[0].time_known)

    def test_404_page_negatively_cached(self) -> None:
        calls = []

        def fake_get(url, params):
            calls.append(params["page"])
            if params["page"] == 1:
                return [
                    capa_item(f"Artist {i}", "<p>May 6, 2027 | 7:00 PM</p>")
                    for i in range(25)
                ]
            raise HTTPError(404, url)

        with tempfile.TemporaryDirectory() as tmp:
            provider = FeedsProvider(
                [CAPA_VENUE], TZ, get=fake_get, now=START, workers=1, cache_dir=tmp
            )
            provider.upcoming("Big Thief", START, END)
            self.assertIn(2, calls)

            def forbidden_get(url, params):
                raise AssertionError("404 page should be negatively cached")

            cached = FeedsProvider(
                [CAPA_VENUE], TZ, get=forbidden_get, now=START, workers=1, cache_dir=tmp
            )
            self.assertEqual(len(cached.upcoming("Big Thief", START, END)), 0)

    def test_index_rejects_tribute_and_short_name_matches(self) -> None:
        # upcoming() matches against a precomputed normalized index; it must
        # keep the same tribute / short-name rules as names_match.
        def fake_get(url, params):
            return [
                {"title": {"rendered": "Taylor Swift Punk Rock Cover Band ∙ May 6, 2027"}, "link": "https://example.com/1"},
                {"title": {"rendered": "TINASHE ∙ May 6, 2027"}, "link": "https://example.com/2"},
            ]

        provider = FeedsProvider([WP_POSTS_VENUE], TZ, get=fake_get, now=START, workers=1)
        self.assertEqual(provider.upcoming("Taylor Swift", START, END), [])
        self.assertEqual(provider.upcoming("Ashe", START, END), [])

    def test_pagination_stops_on_short_page(self) -> None:
        pages = []

        def fake_get(url, params):
            pages.append(params["page"])
            if params["page"] == 1:
                return [
                    capa_item(f"Artist {i}", "<p>May 6, 2027 | 7:00 PM</p>")
                    for i in range(25)
                ]
            if params["page"] == 2:
                return [capa_item("Big Thief", "<p>Friday, May 7, 2027</p>")]
            return []

        provider = FeedsProvider([CAPA_VENUE], TZ, get=fake_get, now=START, workers=2)
        self.assertEqual(len(provider.upcoming("Big Thief", START, END)), 1)
        self.assertEqual(pages[0], 1)
        self.assertIn(2, pages)
        # A short page ends the scan; later pages are not requested.
        self.assertLessEqual(max(pages), 4)


NFL_VENUE = Venue(
    "NYC Stadium",
    "nfl-events",
    "https://venue.test/schedule/event-calendar",
    40.7128,
    -74.0060,
)

NFL_LISTING = """
<div class="nfl-o-event-card">
  <p class="nfl-o-event-card__date">Sat May 15 | 06:00 PM - 11:00 PM</p>
  <div class="nfl-o-event-card__title"><a href="https://venue.test/schedule/event-calendar/big-thief"><p>News headline</p></a></div>
  <div class="nfl-o-event-card__summary"><p>Big Thief is coming to NYC Stadium.</p></div>
  <p class="nfl-o-event-card__location">NYC Stadium</p>
</div>
"""

NFL_DETAIL = "<html><head><title>Big Thief is coming to NYC Stadium</title></head></html>"


OPENDATE_VENUE = Venue(
    "Example Opendate Room",
    "opendate",
    "https://app.opendate.io/v/example-room-1260",
    40.7128,
    -74.0060,
)


def opendate_card(title: str, date: str, when: str, link: str, alt: str = "") -> str:
    return f"""
<div class='col-12'>
<div class='card confirm-card' style='border-radius: 16px;'>
<div class='card-body'>
<img alt='{alt or title}' class='consumer-order-img' src='https://img.test/event.jpg'>
<p class='mb-0 public-listing-text'>
<a target="_parent" class="public-listing-text stretched-link" href="{link}"><strong>
{title}
</strong>
</a></p>
<p class='mb-0 public-listing-date'>{date}</p>
<p class='mb-0 public-listing-date'>{when}</p>
</div>
</div>
</div>
"""


class TestOpendate(unittest.TestCase):
    def test_parses_cards_and_follows_next_pagination(self) -> None:
        page1 = (
            "<html><body>"
            + opendate_card(
                "Mark Normand &amp; Friends",
                "December 16, 2026",
                "Doors: 7:00 PM - Show: 8:00 PM",
                "https://app.opendate.io/e/mark-normand-december-16-2026-1",
            )
            + opendate_card(
                "Big Thief",
                "February 20, 2027",
                "Doors: 7:00 PM",
                "https://app.opendate.io/e/big-thief-february-20-2027-2",
            )
            + '<nav><a class="page-link" rel="next" href="/v/example-room-1260?page=2">2</a></nav>'
            "</body></html>"
        )
        page2 = (
            "<html><body>"
            + opendate_card(
                "Taylor Tomlinson",
                "April 8, 2027",
                "Doors: 8:30 PM - Show: 9:30 PM",
                "https://app.opendate.io/e/taylor-tomlinson-april-08-2027-3",
            )
            + "</body></html>"
        )
        pages = {
            OPENDATE_VENUE.url: page1,
            "https://app.opendate.io/v/example-room-1260?page=2": page2,
        }
        calls = []

        def fake_text(url):
            calls.append(url)
            return pages[url]

        provider = FeedsProvider([OPENDATE_VENUE], TZ, fetch_text=fake_text)
        events = provider.upcoming("Mark Normand", START, END, kind="comedy")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_name, "Mark Normand & Friends")
        self.assertEqual((events[0].start.hour, events[0].start.minute), (20, 0))
        self.assertTrue(events[0].time_known)
        self.assertEqual(events[0].venue, "Example Opendate Room")
        self.assertEqual(events[0].latitude, 40.7128)
        self.assertEqual(events[0].url, "https://app.opendate.io/e/mark-normand-december-16-2026-1")

        no_show_time = provider.upcoming("Big Thief", START, END)
        self.assertEqual(len(no_show_time), 1)
        self.assertEqual(no_show_time[0].start.hour, 20)
        self.assertFalse(no_show_time[0].time_known)

        second_page = provider.upcoming("Taylor Tomlinson", START, END, kind="comedy")
        self.assertEqual(len(second_page), 1)
        self.assertEqual((second_page[0].start.hour, second_page[0].start.minute), (21, 30))
        self.assertTrue(second_page[0].time_known)
        self.assertEqual(
            calls,
            [OPENDATE_VENUE.url, "https://app.opendate.io/v/example-room-1260?page=2"],
        )


class TestNflEvents(unittest.TestCase):
    def test_infers_year_parses_time_and_uses_detail_title(self) -> None:
        calls = []

        def fake_text(url):
            calls.append(url)
            if url.endswith("/event-calendar"):
                return NFL_LISTING
            return NFL_DETAIL

        provider = FeedsProvider([NFL_VENUE], TZ, fetch_text=fake_text, now=START, workers=1)
        events = provider.upcoming("Big Thief", START, END)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_name, "Big Thief is coming to NYC Stadium")
        self.assertEqual(
            (events[0].start.year, events[0].start.month, events[0].start.day, events[0].start.hour),
            (2027, 5, 15, 18),
        )
        self.assertTrue(events[0].time_known)
        self.assertEqual(events[0].venue, "NYC Stadium")
        self.assertEqual(events[0].url, "https://venue.test/schedule/event-calendar/big-thief")
        self.assertEqual(
            calls,
            [
                "https://venue.test/schedule/event-calendar",
                "https://venue.test/schedule/event-calendar/big-thief",
            ],
        )

    def test_year_rolls_forward_when_card_date_has_passed(self) -> None:
        listing = NFL_LISTING.replace("Sat May 15", "Mon Jan 5")

        def fake_text(url):
            if url.endswith("/event-calendar"):
                return listing
            return NFL_DETAIL

        provider = FeedsProvider([NFL_VENUE], TZ, fetch_text=fake_text, now=START, workers=1)
        events = provider.upcoming("Big Thief", START, END)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].start.year, 2027)

    def test_falls_back_to_card_title_when_detail_page_fails(self) -> None:
        listing = NFL_LISTING.replace("News headline", "Big Thief")

        def fake_text(url):
            if url.endswith("/event-calendar"):
                return listing
            raise HTTPError(404, url)

        provider = FeedsProvider([NFL_VENUE], TZ, fetch_text=fake_text, now=START, workers=1)
        events = provider.upcoming("Big Thief", START, END)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_name, "Big Thief")


class TestRssPubDateAndTwoNightRun(unittest.TestCase):
    def test_events_manager_pubdate_is_event_start(self) -> None:
        feed = """<?xml version="1.0" encoding="UTF-8" ?>
<rss version="2.0"><channel><item>
  <title>The Arcadian Wild</title>
  <link>https://venue.test/events/arcadian/</link>
  <pubDate>Mon, 11 Jan 2027 01:00:00 +0000</pubDate>
  <description>01/10/2027 - 8:00 pm</description>
</item></channel></rss>"""
        venue = Venue("Buffalo Test Hall", "rss", "https://venue.test/events/feed/", 42.89, -78.87)
        provider = FeedsProvider([venue], TZ, fetch_text=lambda url: feed)
        events = provider.upcoming("The Arcadian Wild", START, END)
        self.assertEqual(len(events), 1)
        local = events[0].start.astimezone(TZ)
        self.assertEqual((local.month, local.day, local.hour), (1, 10, 20))
        self.assertTrue(events[0].time_known)

    def test_carbonhouse_two_night_run_adds_second_date(self) -> None:
        feed = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0" xmlns:ev="http://purl.org/rss/1.0/modules/event/">
  <channel><item>
    <title>TAYLOR TOMLINSON</title>
    <link>https://venue.test/events/detail/taylor-tomlinson</link>
    <ev:startdate>2027-03-18T23:00:00Z</ev:startdate>
    <ev:enddate>2027-03-19T23:00:00Z</ev:enddate>
    <ev:location>NYC RSS Arena</ev:location>
  </item></channel>
</rss>"""
        provider = FeedsProvider([RSS_VENUE], TZ, fetch_text=lambda url: feed)
        events = provider.upcoming("Taylor Tomlinson", START, END, kind="comedy")
        self.assertEqual([e.start.astimezone(TZ).day for e in events], [18, 19])


class TestLiveNation(unittest.TestCase):
    VENUE = Venue(
        "Example Amp",
        "livenation",
        "https://www.livenation.com/venue/example-events",
        40.5,
        -80.4,
    )
    PAGE = (
        r'<script>{\"name\":\"Creed - the ONE tour\",\"slug\":\"creed\",'
        r'\"url\":\"https://www.ticketmaster.com/creed\",'
        r'\"start_date_local\":\"2027-02-04\",\"start_time_local\":\"19:00:00\"}</script>'
        r'<script>{\"name\":\"Premium Parking: Creed\",\"slug\":\"parking\",'
        r'\"url\":\"https://www.ticketmaster.com/parking\",'
        r'\"start_date_local\":\"2027-02-04\",\"start_time_local\":\"18:00:00\"}</script>'
        r'<script>{\"name\":\"John Legend - An Evening of Songs \u0026 Stories\",'
        r'\"slug\":\"john-legend\",\"url\":\"https://www.ticketmaster.com/john-legend\",'
        r'\"start_date_local\":\"2027-02-05\",\"start_time_local\":\"20:30:00\"}</script>'
    )

    def test_reads_escaped_payload_and_skips_parking(self) -> None:
        provider = FeedsProvider([self.VENUE], TZ, fetch_text=lambda url: self.PAGE)
        events = provider.upcoming("Creed", START, END)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].start.astimezone(TZ).hour, 19)
        legend = provider.upcoming("John Legend", START, END)
        self.assertEqual(legend[0].event_name, "John Legend - An Evening of Songs & Stories")

    def test_jsonld_performers_surface_openers(self) -> None:
        page = self.PAGE + (
            '<script type="application/ld+json">'
            '{"@type":"MusicEvent","name":"Creed - the ONE tour",'
            '"startDate":"2027-02-04T19:00:00-05:00",'
            '"performers":[{"@type":"MusicGroup","name":"Creed"},'
            '{"@type":"MusicGroup","name":"Shinedown"}]}</script>'
        )
        provider = FeedsProvider([self.VENUE], TZ, fetch_text=lambda url: page)
        events = provider.upcoming("Shinedown", START, END)
        self.assertEqual(len(events), 1)
        self.assertEqual(
            events[0].event_name, "Creed - the ONE tour (with Shinedown)"
        )
        # Headliner still matches, once.
        self.assertEqual(len(provider.upcoming("Creed", START, END)), 1)


class TestWebflowCalendar(unittest.TestCase):
    VENUE = Venue(
        "Example Ballroom",
        "webflow-calendar",
        "https://venue.test/shows",
        41.5,
        -81.6,
    )
    PAGE = """<div role="listitem" class="ec-col-item w-dyn-item">
  <div class="title"><div>The Arcadian Wild - Make It Out Alive Tour</div></div>
  <div class="start-date"><div>March 10, 2027</div></div>
  <a aria-label="Buy tickets" href="/shows/the-arcadian-wild-10-mar"></a>
</div>"""

    def test_parses_card_date_and_link(self) -> None:
        provider = FeedsProvider([self.VENUE], TZ, fetch_text=lambda url: self.PAGE)
        events = provider.upcoming("The Arcadian Wild", START, END)
        self.assertEqual(len(events), 1)
        local = events[0].start.astimezone(TZ)
        self.assertEqual((local.month, local.day), (3, 10))
        self.assertFalse(events[0].time_known)
        self.assertEqual(events[0].url, "https://venue.test/shows/the-arcadian-wild-10-mar")


class TestHtmlTable(unittest.TestCase):
    VENUE = Venue(
        "Example Stadium",
        "html-table",
        "https://venue.test/summer",
        40.0,
        -83.0,
    )
    PAGE = """<table><tr><th>Date</th><th>Event</th></tr>
<tr><td><p>Saturday, May 15, 2027</p></td><td><p>Noah Kahan</p></td>
<td><a href="https://venue.test/tickets/noah">Buy Tickets</a></td></tr></table>"""

    def test_parses_date_and_title_cells(self) -> None:
        provider = FeedsProvider([self.VENUE], TZ, fetch_text=lambda url: self.PAGE)
        events = provider.upcoming("Noah Kahan", START, END)
        self.assertEqual(len(events), 1)
        local = events[0].start.astimezone(TZ)
        self.assertEqual((local.month, local.day, local.hour), (5, 15, 20))
        self.assertFalse(events[0].time_known)
        self.assertEqual(events[0].url, "https://venue.test/tickets/noah")


class TestEmbeddedIcal(unittest.TestCase):
    VENUE = Venue(
        "Example Casino",
        "embedded-ical",
        "https://venue.test/entertainment/event-calendar",
        40.4,
        -80.0,
    )

    def test_reads_data_url_vevent_from_detail_page(self) -> None:
        ical = (
            "BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\n"
            "DTSTART:20270520T200000\r\n"
            "SUMMARY:Tom Segura\r\n"
            "LOCATION:The Event Center\r\n"
            "END:VEVENT\r\nEND:VCALENDAR"
        )
        listing = '<a href="/entertainment/tom-segura">Tom Segura</a>'
        detail = (
            '<a href="data:text/calendar;charset=utf8,'
            + urllib.parse.quote(ical)
            + '">Add to Calendar</a>'
        )
        pages = {
            self.VENUE.url: listing,
            "https://venue.test/entertainment/tom-segura": detail,
        }
        provider = FeedsProvider([self.VENUE], TZ, fetch_text=lambda url: pages[url])
        events = provider.upcoming("Tom Segura", START, END, kind="comedy")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].start.astimezone(TZ).hour, 20)
        self.assertTrue(events[0].time_known)
        self.assertEqual(events[0].url, "https://venue.test/entertainment/tom-segura")


class TestSupportActs(unittest.TestCase):
    def test_rss_appends_support_acts_from_description(self) -> None:
        feed = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0" xmlns:ev="http://purl.org/rss/1.0/modules/event/">
  <channel>
    <item>
      <title>Noah Kahan</title>
      <link>https://venue.test/events/noah</link>
      <ev:startdate>2027-05-15T20:00:00Z</ev:startdate>
      <ev:location>NYC RSS Arena</ev:location>
      <description>&lt;p&gt;With Big Thief and The National.&lt;/p&gt;</description>
    </item>
  </channel>
</rss>"""

        provider = FeedsProvider([RSS_VENUE], TZ, fetch_text=lambda url: feed)
        events = provider.upcoming("Big Thief", START, END)
        self.assertEqual(len(events), 1)
        self.assertIn("(with Big Thief and The National)", events[0].event_name)

    def test_nfl_appends_support_acts_from_summary(self) -> None:
        listing = NFL_LISTING.replace(
            "Big Thief is coming to NYC Stadium.",
            "Big Thief with special guests The National!",
        )

        def fake_text(url):
            if url.endswith("/event-calendar"):
                return listing
            return NFL_DETAIL

        provider = FeedsProvider([NFL_VENUE], TZ, fetch_text=fake_text, now=START, workers=1)
        events = provider.upcoming("The National", START, END)
        self.assertEqual(len(events), 1)
        self.assertIn("(with The National)", events[0].event_name)
