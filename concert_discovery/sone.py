"""Minimal stdlib client for Sone's built-in MCP server.

Sone (https://github.com/lullabyX/Sone) is a FOSS Tidal client whose MCP server
exposes `get_favorite_artists`. Enable MCP in Sone's settings; the URL it shows
embeds a per-install token:

    http://127.0.0.1:5577/<token>/mcp

This talks streamable-HTTP JSON-RPC 2.0 (stateless mode, JSON responses), so no
third-party MCP SDK is needed. It only *reads* favorites — it never automates
login or account changes.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

from . import __version__

PROTOCOL_VERSION = "2024-11-05"
DEFAULT_URL = "http://127.0.0.1:5577/mcp"

Post = Callable[[str, dict[str, Any], dict[str, str], float], Any]


class SoneError(RuntimeError):
    """Sone MCP could not be reached or returned an error."""


def resolve_url(url: str | None = None, token: str | None = None) -> str:
    """Build the MCP URL, folding a bare token into Sone's `/<token>/mcp` path."""
    raw = (url or os.environ.get("SONE_MCP_URL") or DEFAULT_URL).strip().rstrip("/")
    tok = (token if token is not None else os.environ.get("SONE_MCP_TOKEN") or "").strip()
    if not tok:
        return raw
    base = raw.removesuffix("/mcp")
    if tok in base.split("/"):
        return raw
    return f"{base}/{tok}/mcp"


class SoneClient:
    def __init__(
        self,
        url: str | None = None,
        token: str | None = None,
        *,
        timeout: float = 30.0,
        post: Post | None = None,
    ) -> None:
        self.url = resolve_url(url, token)
        self.timeout = timeout
        self._post: Post = post or _post_json
        self._next_id = 0
        self._initialized = False

    def initialize(self) -> dict[str, Any]:
        result = self._request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "concert-discovery", "version": __version__},
            },
        )
        self._notify("notifications/initialized")
        self._initialized = True
        return result

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self._initialized:
            self.initialize()
        return self._request("tools/call", {"name": name, "arguments": arguments or {}})

    def favorite_artists(self, *, page_size: int = 100) -> list[str]:
        """All favorite artist names, newest first, de-duplicated case-insensitively."""
        names: list[str] = []
        seen: set[str] = set()
        offset = 0
        while True:
            result = self.call_tool("get_favorite_artists", {"limit": page_size, "offset": offset})
            payload = _tool_payload(result, "get_favorite_artists")
            batch = payload.get("artists") or []
            for item in batch:
                name = str(item.get("name", "")).strip() if isinstance(item, dict) else ""
                key = name.casefold()
                if name and key not in seen:
                    seen.add(key)
                    names.append(name)
            offset += len(batch)
            total = int(payload.get("total") or 0)
            if not batch or (total and offset >= total):
                return names

    def _request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self._next_id += 1
        response = self._send(
            {"jsonrpc": "2.0", "id": self._next_id, "method": method, "params": params}
        )
        error = response.get("error")
        if error:
            message = error.get("message", error) if isinstance(error, dict) else error
            raise SoneError(f"Sone MCP {method} failed: {message}")
        return response.get("result") or {}

    def _notify(self, method: str) -> None:
        self._send({"jsonrpc": "2.0", "method": method})

    def _send(self, payload: dict[str, Any]) -> dict[str, Any]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": PROTOCOL_VERSION,
        }
        return self._post(self.url, payload, headers, self.timeout)


def _post_json(
    url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float
) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            content_type = resp.headers.get_content_type()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:500]
        raise SoneError(f"HTTP {exc.code} from Sone MCP at {url}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise SoneError(f"cannot reach Sone MCP at {url}: {exc.reason}") from exc
    return _decode(raw, content_type)


def _decode(raw: str, content_type: str = "application/json") -> dict[str, Any]:
    """Parse a plain JSON body or a one-shot SSE `data:` frame."""
    text = raw.strip()
    if not text:
        return {}
    if content_type == "text/event-stream" or text.startswith(("event:", "data:")):
        data = "\n".join(
            line[5:].lstrip() for line in text.splitlines() if line.startswith("data:")
        )
        text = data.strip() or "{}"
    return json.loads(text)


def _tool_payload(result: dict[str, Any], tool: str) -> dict[str, Any]:
    if result.get("isError"):
        raise SoneError(f"Sone tool {tool} returned an error")
    structured = result.get("structuredContent")
    if isinstance(structured, dict):
        return structured
    for block in result.get("content") or []:
        if isinstance(block, dict) and block.get("type") == "text":
            try:
                parsed = json.loads(block.get("text") or "")
            except json.JSONDecodeError as exc:
                raise SoneError(f"Sone tool {tool} returned non-JSON text") from exc
            if isinstance(parsed, dict):
                return parsed
    return {}
