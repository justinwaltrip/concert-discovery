from __future__ import annotations

import json
import unittest
from typing import Any

from concert_discovery.sone import (
    SoneClient,
    SoneError,
    _decode,
    _tool_payload,
    resolve_url,
)


def _result(payload: dict[str, Any]) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": json.dumps(payload)}]}


class FakeSone:
    """In-memory stand-in for Sone's MCP server (initialize + favorites paging)."""

    def __init__(self, artists: list[str], *, cap: int = 100) -> None:
        self.artists = [{"id": i, "name": n} for i, n in enumerate(artists)]
        self.cap = cap
        self.calls: list[dict[str, Any]] = []

    def __call__(
        self, url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float
    ) -> dict[str, Any]:
        self.calls.append(payload)
        method = payload["method"]
        if method == "initialize":
            return {"jsonrpc": "2.0", "id": payload["id"], "result": {"protocolVersion": "2024-11-05"}}
        if method == "notifications/initialized":
            return {}
        if method == "tools/call":
            args = payload["params"]["arguments"]
            limit = min(int(args.get("limit", 50)), self.cap)
            offset = int(args.get("offset", 0))
            batch = self.artists[offset : offset + limit]
            return {
                "jsonrpc": "2.0",
                "id": payload["id"],
                "result": _result(
                    {"artists": batch, "total": len(self.artists), "offset": offset, "limit": limit}
                ),
            }
        raise AssertionError(f"unexpected method {method}")


class TestResolveUrl(unittest.TestCase):
    def test_default(self) -> None:
        self.assertEqual(resolve_url("", ""), "http://127.0.0.1:5577/mcp")

    def test_token_folded_into_path(self) -> None:
        self.assertEqual(
            resolve_url("http://127.0.0.1:5577/mcp", "abc"),
            "http://127.0.0.1:5577/abc/mcp",
        )

    def test_token_already_present(self) -> None:
        url = "http://127.0.0.1:5577/abc/mcp"
        self.assertEqual(resolve_url(url, "abc"), url)


class TestDecode(unittest.TestCase):
    def test_plain_json(self) -> None:
        self.assertEqual(_decode('{"ok": true}'), {"ok": True})

    def test_sse_frame(self) -> None:
        frame = 'event: message\ndata: {"ok": true}\n\n'
        self.assertEqual(_decode(frame, "text/event-stream"), {"ok": True})

    def test_empty(self) -> None:
        self.assertEqual(_decode(""), {})


class TestToolPayload(unittest.TestCase):
    def test_text_content(self) -> None:
        self.assertEqual(_tool_payload(_result({"a": 1}), "t"), {"a": 1})

    def test_structured_content(self) -> None:
        self.assertEqual(_tool_payload({"structuredContent": {"a": 2}}, "t"), {"a": 2})

    def test_is_error(self) -> None:
        with self.assertRaises(SoneError):
            _tool_payload({"isError": True}, "t")


class TestFavoriteArtists(unittest.TestCase):
    def test_paginates_until_total(self) -> None:
        fake = FakeSone(["A", "B", "C"], cap=2)
        names = SoneClient("http://x/mcp", post=fake).favorite_artists(page_size=2)
        self.assertEqual(names, ["A", "B", "C"])
        tool_calls = [c for c in fake.calls if c["method"] == "tools/call"]
        self.assertEqual([c["params"]["arguments"]["offset"] for c in tool_calls], [0, 2])

    def test_dedupes_case_insensitively(self) -> None:
        fake = FakeSone(["Big Thief", "big thief", "Radiohead"])
        names = SoneClient("http://x/mcp", post=fake).favorite_artists()
        self.assertEqual(names, ["Big Thief", "Radiohead"])

    def test_initializes_once(self) -> None:
        fake = FakeSone(["A"])
        client = SoneClient("http://x/mcp", post=fake)
        client.favorite_artists()
        client.favorite_artists()
        methods = [c["method"] for c in fake.calls]
        self.assertEqual(methods.count("initialize"), 1)

    def test_rpc_error_raises(self) -> None:
        def boom(url, payload, headers, timeout):
            if payload["method"] == "initialize":
                return {"jsonrpc": "2.0", "id": 1, "result": {}}
            if payload["method"] == "notifications/initialized":
                return {}
            return {"jsonrpc": "2.0", "id": payload["id"], "error": {"message": "no user"}}

        with self.assertRaises(SoneError):
            SoneClient("http://x/mcp", post=boom).favorite_artists()


if __name__ == "__main__":
    unittest.main()
