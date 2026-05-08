"""Async HTTP client with structured logging, retry, and timeouts.

Every connector and crawler in Datacrawlr ultimately funnels through
``HttpClient`` so that:

    - the configured ``USER_AGENT`` (with a contact URL) goes out on every request,
    - transient failures (connection errors, 5xx, 429) retry with exponential
      backoff, but 4xx (other than 429) raise immediately so we don't hammer
      sources for genuine client mistakes,
    - every attempt is structured-logged with status + duration + attempt
      count, ready to roll up into the audit log.
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from types import TracebackType
from typing import Any

import httpx
from tenacity import (
    AsyncRetrying,
    RetryError,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

from datacrawlr.settings import get_settings
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


class HttpRetryableError(Exception):
    """Raised internally to signal that ``tenacity`` should retry."""

    def __init__(self, status_code: int, message: str = "") -> None:
        super().__init__(f"retryable {status_code}: {message}")
        self.status_code = status_code


_RETRYABLE = (HttpRetryableError, httpx.ConnectError, httpx.ReadError, httpx.ReadTimeout)


class HttpClient:
    """Async HTTP client with retry, timeout, and User-Agent.

    Use as an async context manager so the underlying connection pool is
    cleaned up::

        async with HttpClient(base_url="https://huggingface.co/api") as http:
            data = await http.get_json("/datasets")
    """

    def __init__(
        self,
        base_url: str | None = None,
        headers: Mapping[str, str] | None = None,
        timeout: float | None = None,
        max_retries: int = 3,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        settings = get_settings()
        merged_headers = {"User-Agent": settings.user_agent}
        if headers:
            merged_headers.update(dict(headers))
        self._client = httpx.AsyncClient(
            base_url=base_url or "",
            headers=merged_headers,
            timeout=timeout or settings.default_timeout_seconds,
            follow_redirects=True,
            transport=transport,
        )
        self._max_attempts = max_retries + 1

    async def __aenter__(self) -> HttpClient:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.close()

    async def close(self) -> None:
        await self._client.aclose()

    # ------------------------------------------------------------------
    # Verbs
    # ------------------------------------------------------------------

    async def get(
        self,
        url: str,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> httpx.Response:
        """GET ``url`` with retry. Raises ``HTTPStatusError`` on non-retryable 4xx."""
        return await self._request("GET", url, params=params, headers=headers)

    async def get_json(
        self,
        url: str,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Any:
        """GET + ``raise_for_status`` + parsed JSON body."""
        response = await self.get(url, params=params, headers=headers)
        response.raise_for_status()
        return response.json()

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    async def _request(
        self,
        method: str,
        url: str,
        *,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> httpx.Response:
        attempt_no = 0
        try:
            async for attempt in AsyncRetrying(
                stop=stop_after_attempt(self._max_attempts),
                wait=wait_exponential_jitter(initial=1.0, max=30.0, jitter=1.0),
                retry=retry_if_exception_type(_RETRYABLE),
                reraise=True,
            ):
                with attempt:
                    attempt_no = attempt.retry_state.attempt_number
                    started = time.perf_counter()
                    response = await self._client.request(
                        method, url, params=params, headers=headers
                    )
                    duration_ms = round((time.perf_counter() - started) * 1000, 1)
                    log.info(
                        "http_request",
                        method=method,
                        url=str(response.url),
                        status=response.status_code,
                        duration_ms=duration_ms,
                        attempt=attempt_no,
                    )
                    if 500 <= response.status_code < 600:
                        raise HttpRetryableError(response.status_code, "server error")
                    if response.status_code == 429:
                        raise HttpRetryableError(response.status_code, "rate limited")
                    return response
        except RetryError as exc:  # pragma: no cover — reraise=True keeps inner up
            inner = exc.last_attempt.exception()
            if inner is not None:
                raise inner from exc
            raise
        # Unreachable: AsyncRetrying always either yields or raises.
        raise RuntimeError("HttpClient._request exited without producing a response")
