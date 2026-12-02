"""Polite HTTP for official sources (spec 11.1): a User-Agent naming DealTrace, at most one request per second
per host, conditional requests (ETag, Last-Modified), and retries on 429 and 5xx with exponential backoff
(tenacity, 5 attempts). The four clients live in the sibling modules."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from app.core.otel import span

USER_AGENT = "DealTrace-RegWatch/0.1 (F&I compliance research prototype; synthetic data only)"
MIN_INTERVAL_S = 1.0


@dataclass(frozen=True)
class FetchResult:
    url: str
    status: int  # 200, or 304 when unchanged
    content: bytes
    mime_type: str
    etag: str | None
    last_modified: str | None

    @property
    def unchanged(self) -> bool:
        return self.status == 304


class RetryableStatus(Exception):
    def __init__(self, status: int) -> None:
        super().__init__(f"HTTP {status}")
        self.status = status


def _retryable(exc: BaseException) -> bool:
    return isinstance(exc, RetryableStatus | httpx.TransportError)


class PoliteFetcher:
    """One instance per process; the per-host clock is shared by every source client."""

    def __init__(self, client: httpx.Client | None = None, min_interval: float = MIN_INTERVAL_S) -> None:
        self.client = client or httpx.Client(timeout=60, follow_redirects=True)
        self.min_interval = min_interval
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()

    def _wait_turn(self, host: str) -> None:
        with self._lock:
            now = time.monotonic()
            wait = self._last.get(host, 0.0) + self.min_interval - now
            if wait > 0:
                time.sleep(wait)
            self._last[host] = time.monotonic()

    @retry(
        retry=retry_if_exception(_retryable),
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=1, max=30),
        reraise=True,
    )
    def get(
        self,
        url: str,
        *,
        etag: str | None = None,
        last_modified: str | None = None,
        params: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> FetchResult:
        self._wait_turn(urlparse(url).netloc)
        h = {"User-Agent": USER_AGENT, **(headers or {})}
        if etag:
            h["If-None-Match"] = etag
        if last_modified:
            h["If-Modified-Since"] = last_modified
        r = self.client.get(url, headers=h, params=params)
        if r.status_code == 429 or r.status_code >= 500:
            raise RetryableStatus(r.status_code)
        if r.status_code not in (200, 304):
            r.raise_for_status()
        return _result(r)

    @retry(
        retry=retry_if_exception(_retryable),
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=1, max=30),
        reraise=True,
    )
    def post_form(self, url: str, data: dict[str, str]) -> FetchResult:
        """A form submission, as a browser makes when a link on a JSF page is clicked (leginfo version lists)."""
        self._wait_turn(urlparse(url).netloc)
        r = self.client.post(url, data=data, headers={"User-Agent": USER_AGENT})
        if r.status_code == 429 or r.status_code >= 500:
            raise RetryableStatus(r.status_code)
        r.raise_for_status()
        return _result(r)


def _result(r: httpx.Response) -> FetchResult:
    with span("regwatch.fetch", source=r.url.host, status=r.status_code, bytes=len(r.content)):
        return _build(r)


def _build(r: httpx.Response) -> FetchResult:
    return FetchResult(
        url=str(r.url),
        status=r.status_code,
        content=r.content if r.status_code == 200 else b"",
        mime_type=r.headers.get("content-type", "application/octet-stream").split(";")[0].strip(),
        etag=r.headers.get("etag"),
        last_modified=r.headers.get("last-modified"),
    )
