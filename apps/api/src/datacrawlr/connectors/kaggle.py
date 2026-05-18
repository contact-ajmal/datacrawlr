"""Kaggle Datasets connector.

API docs: https://www.kaggle.com/docs/api

Auth is required for the public datasets endpoint — Kaggle gates *all*
list/view calls behind ``Authorization: Basic`` using a username + API
key pair. We pull both from settings; if either is missing the connector
declares itself unhealthy at boot rather than failing every batch with a
401.

Pagination is integer ``page`` (1-based) with a fixed page size (max 20
upstream). Cursor = next page number as a string. The list endpoint
returns a flat array — no envelope, no ``has_more`` flag — so we infer
"done" from the response being shorter than the requested page size.

Rate limit: 1.0 rps. Kaggle doesn't publish a hard ceiling, but multiple
community reports converge on "be respectful or get throttled", and the
spec calls for 1-2 rps.
"""

from __future__ import annotations

import base64
from typing import Any

from datacrawlr.connectors.base import (
    BaseConnector,
    ConnectorContext,
    ConnectorResult,
    RawDataset,
)
from datacrawlr.models.enums import SourcePlatform
from datacrawlr.settings import get_settings
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


class KaggleConnector(BaseConnector):
    source_platform = SourcePlatform.KAGGLE
    source_name = "Kaggle Datasets"
    requires_auth = True
    default_rate_limit_rps = 1.0
    BASE_URL = "https://www.kaggle.com/api/v1"

    # Kaggle's pageSize is fixed at 20 — passing larger values is silently
    # truncated. Cap here to keep the cursor math honest.
    _PAGE_SIZE = 20

    # ------------------------------------------------------------------
    # Public connector contract
    # ------------------------------------------------------------------

    async def fetch_batch(
        self, ctx: ConnectorContext, batch_size: int = 100
    ) -> ConnectorResult:
        page = int(ctx.cursor or "1")
        page_size = min(batch_size, self._PAGE_SIZE)
        sort = (ctx.config or {}).get("sort_by", "hottest")

        url = (
            f"{self.BASE_URL}/datasets/list"
            f"?page={page}&pageSize={page_size}&sortBy={sort}"
        )
        await self.rate_limiter.acquire_for(url)

        auth_headers = self._auth_headers()
        if auth_headers is None:
            log.warning("kaggle_missing_credentials", page=page)
            return ConnectorResult(
                datasets=[],
                next_cursor=None,
                has_more=False,
                errors=["KAGGLE_USERNAME and KAGGLE_KEY are required"],
            )

        response = await self.http.get(url, headers=auth_headers)
        response.raise_for_status()
        body = response.json()
        if not isinstance(body, list):
            log.warning("kaggle_unexpected_envelope", page=page, type=type(body).__name__)
            return ConnectorResult(datasets=[], next_cursor=None, has_more=False)

        kept: list[RawDataset] = []
        skipped = 0
        for entry in body:
            if not isinstance(entry, dict):
                skipped += 1
                continue
            if self._should_skip(entry):
                skipped += 1
                log.info(
                    "kaggle_skip",
                    ref=entry.get("ref"),
                    reason=self._skip_reason(entry),
                )
                continue
            kept.append(self._build_raw(entry))

        has_more = len(body) >= page_size
        next_cursor = str(page + 1) if has_more else None

        log.info(
            "kaggle_batch",
            page=page,
            received=len(body),
            kept=len(kept),
            skipped=skipped,
            has_more=has_more,
        )
        return ConnectorResult(
            datasets=kept,
            next_cursor=next_cursor,
            has_more=has_more,
        )

    async def fetch_one(self, source_native_id: str) -> RawDataset | None:
        """Refresh one dataset. ``source_native_id`` is ``"{owner}/{slug}"``."""
        if "/" not in source_native_id:
            log.warning("kaggle_fetch_one_bad_ref", ref=source_native_id)
            return None
        url = f"{self.BASE_URL}/datasets/view/{source_native_id}"
        await self.rate_limiter.acquire_for(url)

        auth_headers = self._auth_headers()
        if auth_headers is None:
            return None
        response = await self.http.get(url, headers=auth_headers)
        if response.status_code == 404:
            return None
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            return None
        # ``view`` omits ``ref`` on some responses; restore it so the
        # adapter has a deterministic owner+slug to chew on.
        payload.setdefault("ref", source_native_id)
        if self._should_skip(payload):
            return None
        return self._build_raw(payload)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _auth_headers() -> dict[str, str] | None:
        """Build an Authorization header from whichever creds are present.

        Resolution order:
            1. ``KAGGLE_USERNAME`` + ``KAGGLE_KEY`` → HTTP Basic. This is
               the format the official Python SDK reads out of
               ``~/.kaggle/kaggle.json`` and is what every Kaggle API doc
               example uses.
            2. ``KAGGLE_API_TOKEN`` alone → HTTP Bearer. Modern PATs
               (``KGAT_…``) can be presented this way against the v1
               endpoints; Kaggle's response is the only ground truth, so
               we'll find out fast if it 401s.

        Returns ``None`` when no usable credential is configured.
        """
        settings = get_settings()
        username = settings.kaggle_username
        key = settings.kaggle_key
        if username and key:
            raw = f"{username}:{key}".encode()
            encoded = base64.b64encode(raw).decode("ascii")
            return {"Authorization": f"Basic {encoded}"}
        token = settings.kaggle_api_token
        if token:
            return {"Authorization": f"Bearer {token}"}
        return None

    @staticmethod
    def _should_skip(entry: dict[str, Any]) -> bool:
        """Filter rules per the Phase 9.1 spec.

        Skip datasets that are:
          * Behind a competition (``isCompetitionDataset``).
          * Private and licensed as ``unknown`` (low-signal placeholder
            rows; production crawls would still pull these but the
            metadata is too thin to be useful).
        """
        if entry.get("isCompetitionDataset"):
            return True
        is_private = bool(entry.get("isPrivate"))
        license_name = str(entry.get("licenseName") or "").strip().lower()
        if is_private and license_name in {"", "unknown"}:
            return True
        return False

    @staticmethod
    def _skip_reason(entry: dict[str, Any]) -> str:
        if entry.get("isCompetitionDataset"):
            return "competition-dataset"
        return "private-without-license"

    def _build_raw(self, entry: dict[str, Any]) -> RawDataset:
        ref = str(entry.get("ref") or "").strip()
        if not ref:
            owner = entry.get("ownerRef") or entry.get("ownerName") or "anon"
            slug = entry.get("urlSlug") or entry.get("name") or "unknown"
            ref = f"{owner}/{slug}"
        url = entry.get("url") or f"https://www.kaggle.com/datasets/{ref}"
        return RawDataset.model_validate(
            {
                "source_native_id": ref,
                "source_platform": self.source_platform,
                "payload": entry,
                "source_url": url,
            }
        )
