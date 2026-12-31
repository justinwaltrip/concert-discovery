from __future__ import annotations

import gzip
import io
import unittest
import urllib.error
import zlib
from unittest import mock

from concert_discovery import http
from concert_discovery.http import HTTPError, _decode_body, get_text


class TestDecodeBody(unittest.TestCase):
    def test_gzip_by_header(self) -> None:
        self.assertEqual(_decode_body(gzip.compress(b"<rss/>"), "gzip"), b"<rss/>")

    def test_gzip_sniffed_without_header(self) -> None:
        self.assertEqual(_decode_body(gzip.compress(b"<rss/>"), None), b"<rss/>")

    def test_deflate(self) -> None:
        self.assertEqual(_decode_body(zlib.compress(b"<rss/>"), "deflate"), b"<rss/>")

    def test_plain_passthrough(self) -> None:
        self.assertEqual(_decode_body(b"<rss/>", None), b"<rss/>")


class _Resp:
    def __init__(self, raw: bytes, encoding: str | None = None) -> None:
        self._raw = raw
        self.headers = {"Content-Encoding": encoding} if encoding else {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self) -> bytes:
        return self._raw


class TestGetText(unittest.TestCase):
    def test_gzip_response_is_decoded(self) -> None:
        with mock.patch.object(
            http.urllib.request, "urlopen", return_value=_Resp(gzip.compress(b"hi"), "gzip")
        ):
            self.assertEqual(get_text("https://example.test/feed"), "hi")

    def test_429_is_retried(self) -> None:
        err = urllib.error.HTTPError(
            "https://example.test/feed", 429, "Too Many Requests", {}, io.BytesIO(b"")
        )
        with (
            mock.patch.object(http.urllib.request, "urlopen", side_effect=[err, _Resp(b"ok")]),
            mock.patch.object(http.time, "sleep") as sleep,
        ):
            self.assertEqual(get_text("https://example.test/feed"), "ok")
        self.assertEqual(sleep.call_count, 1)

    def test_404_is_not_retried(self) -> None:
        err = urllib.error.HTTPError(
            "https://example.test/feed", 404, "Not Found", {}, io.BytesIO(b"gone")
        )
        with (
            mock.patch.object(http.urllib.request, "urlopen", side_effect=err) as opener,
            self.assertRaises(HTTPError) as ctx,
        ):
            get_text("https://example.test/feed")
        self.assertEqual(ctx.exception.status, 404)
        self.assertEqual(opener.call_count, 1)


if __name__ == "__main__":
    unittest.main()
