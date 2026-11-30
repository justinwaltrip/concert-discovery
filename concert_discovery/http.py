"""Tiny JSON-over-HTTP helper using only the standard library."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


class HTTPError(RuntimeError):
    def __init__(self, status: int, url: str, body: str = "") -> None:
        self.status = status
        self.url = url
        self.body = body
        super().__init__(f"HTTP {status} for {url}")


class _RateLimiter:
    def __init__(self, min_interval: float) -> None:
        self.min_interval = min_interval
        self._last = 0.0

    def wait(self) -> None:
        if self.min_interval <= 0:
            return
        delta = time.monotonic() - self._last
        if delta < self.min_interval:
            time.sleep(self.min_interval - delta)
        self._last = time.monotonic()


def get_json(
    base_url: str,
    params: dict[str, Any] | None = None,
    *,
    headers: dict[str, str] | None = None,
    limiter: _RateLimiter | None = None,
    timeout: float = 30.0,
) -> Any:
    return json.loads(
        get_text(
            base_url, params, headers=headers, limiter=limiter, timeout=timeout
        )
    )


def get_text(
    base_url: str,
    params: dict[str, Any] | None = None,
    *,
    headers: dict[str, str] | None = None,
    limiter: _RateLimiter | None = None,
    timeout: float = 30.0,
) -> str:
    url = base_url
    if params:
        url = f"{base_url}?{urllib.parse.urlencode(params)}"
    if limiter:
        limiter.wait()

    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:  # pragma: no cover - network path
        body = ""
        try:
            body = exc.read().decode("utf-8", "replace")[:500]
        except Exception:  # noqa: BLE001, S110 - best-effort body for the error message
            pass
        raise HTTPError(exc.code, url, body) from exc


def make_limiter(min_interval: float) -> _RateLimiter:
    return _RateLimiter(min_interval)
