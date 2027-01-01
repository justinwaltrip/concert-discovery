from __future__ import annotations

import io
import unittest
from contextlib import redirect_stderr

from concert_discovery.timing import elapsed, format_duration, timed


class TestFormatDuration(unittest.TestCase):
    def test_under_a_minute(self) -> None:
        self.assertEqual(format_duration(0), "0.00s")
        self.assertEqual(format_duration(1.234), "1.23s")
        self.assertEqual(format_duration(59.999), "60.00s")

    def test_at_or_above_a_minute(self) -> None:
        self.assertEqual(format_duration(60), "1m 00.00s")
        self.assertEqual(format_duration(65.5), "1m 05.50s")
        self.assertEqual(format_duration(125.25), "2m 05.25s")


class TestTimed(unittest.TestCase):
    def test_logs_elapsed_on_exit(self) -> None:
        out = io.StringIO()
        with redirect_stderr(out), timed("example"):
            pass
        self.assertRegex(out.getvalue(), r"^  timing: example: [\d.]+s\n$")

    def test_logs_even_on_exception(self) -> None:
        out = io.StringIO()
        with redirect_stderr(out), self.assertRaises(RuntimeError), timed("boom"):
            raise RuntimeError("nope")
        self.assertIn("timing: boom:", out.getvalue())

    def test_elapsed_is_nonnegative(self) -> None:
        import time

        self.assertRegex(elapsed(time.perf_counter()), r"^[\d.]+s$")


if __name__ == "__main__":
    unittest.main()
