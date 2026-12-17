from __future__ import annotations

import unittest

from concert_discovery.providers.ticketmaster import parse_events

SAMPLE = {
    "_embedded": {
        "events": [
            {
                "name": "Phoebe Bridgers",
                "url": "https://www.ticketmaster.com/event/1",
                "dates": {"start": {"dateTime": "2026-12-05T20:00:00Z"}},
                "_embedded": {
                    "attractions": [{"name": "Phoebe Bridgers"}],
                    "venues": [
                        {
                            "name": "Brooklyn Steel",
                            "city": {"name": "Brooklyn"},
                            "state": {"name": "NY"},
                            "country": {"name": "United States"},
                            "location": {"latitude": "40.7195", "longitude": "-73.9474"},
                        }
                    ],
                },
            },
            {
                "name": "Taylor Swift Tribute Night",
                "dates": {"start": {"localDate": "2026-12-07"}},
                "_embedded": {"attractions": [{"name": "Phoebe Bridgers"}], "venues": []},
            },
            {
                "name": "Unrelated Festival",
                "dates": {"start": {"localDate": "2026-12-07"}},
                "_embedded": {"attractions": [{"name": "Some Other Band"}], "venues": []},
            },
        ]
    }
}


class TestTicketmasterParse(unittest.TestCase):
    def test_filters_unrelated_and_parses_fields(self) -> None:
        events = parse_events(SAMPLE, "Phoebe Bridgers")
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event.venue, "Brooklyn Steel")
        self.assertEqual(event.city, "Brooklyn")
        self.assertEqual(event.latitude, 40.7195)
        self.assertEqual(event.source, "ticketmaster")
        self.assertIsNotNone(event.start.tzinfo)

    def test_drops_tribute_event_names(self) -> None:
        tribute = {
            "_embedded": {
                "events": [
                    {
                        "name": "Phoebe Bridgers Tribute Night",
                        "dates": {"start": {"localDate": "2026-12-07"}},
                        "_embedded": {"attractions": [{"name": "Phoebe Bridgers"}], "venues": []},
                    }
                ]
            }
        }
        self.assertEqual(parse_events(tribute, "Phoebe Bridgers"), [])

    def test_empty_payload(self) -> None:
        self.assertEqual(parse_events({}, "X"), [])

    def test_comedy_kind_is_propagated(self) -> None:
        events = parse_events(SAMPLE, "Phoebe Bridgers", kind="comedy")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].kind, "comedy")


if __name__ == "__main__":
    unittest.main()
