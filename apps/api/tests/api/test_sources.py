"""Tests for /v1/sources."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from datacrawlr.models.enums import SourcePlatform
from datacrawlr.models.orm import SourceRow

from .conftest import StubSession


def _source(**overrides: object) -> SourceRow:
    now = datetime.now(UTC)
    row = SourceRow(
        name=overrides.get("name", "HuggingFace Datasets"),
        platform=overrides.get("platform", SourcePlatform.HUGGINGFACE),
        base_url=overrides.get("base_url", "https://huggingface.co/api"),
        refresh_cadence_seconds=overrides.get("refresh_cadence_seconds", 3600),
        rate_limit_rps=overrides.get("rate_limit_rps", 2.0),
        last_run_at=overrides.get("last_run_at", now),
        last_success_at=overrides.get("last_success_at", now),
        total_datasets=overrides.get("total_datasets", 100),
        status=overrides.get("status", "active"),
        config={},
    )
    row.id = uuid.uuid4()
    return row


def test_list_sources_returns_platforms_with_stats(
    client: TestClient, stub_session: StubSession
) -> None:
    rows = [
        _source(name="HuggingFace", platform=SourcePlatform.HUGGINGFACE, total_datasets=120),
        _source(name="Zenodo", platform=SourcePlatform.ZENODO, total_datasets=45),
    ]
    stub_session.set_rows(rows)

    resp = client.get("/v1/sources/")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert isinstance(body, list)
    assert len(body) == 2
    names = {item["name"] for item in body}
    assert names == {"HuggingFace", "Zenodo"}
    # camelCase wire format
    assert "totalDatasets" in body[0]
    assert "refreshCadenceSeconds" in body[0]


def test_source_health_404_for_unknown_platform(client: TestClient) -> None:
    resp = client.get("/v1/sources/not-a-platform/health")
    assert resp.status_code == 404


def test_source_health_404_when_no_rows(
    client: TestClient, stub_session: StubSession
) -> None:
    stub_session.set_rows([])
    resp = client.get(f"/v1/sources/{SourcePlatform.HUGGINGFACE.value}/health")
    assert resp.status_code == 404


def test_source_health_reports_ok_when_fresh(
    client: TestClient, stub_session: StubSession
) -> None:
    now = datetime.now(UTC)
    rows = [
        _source(
            platform=SourcePlatform.HUGGINGFACE,
            last_success_at=now - timedelta(minutes=5),
            last_run_at=now,
            status="active",
        )
    ]
    stub_session.set_rows(rows)
    resp = client.get(f"/v1/sources/{SourcePlatform.HUGGINGFACE.value}/health")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["platform"] == SourcePlatform.HUGGINGFACE.value


def test_source_health_reports_stale_when_old(
    client: TestClient, stub_session: StubSession
) -> None:
    now = datetime.now(UTC)
    rows = [
        _source(
            platform=SourcePlatform.HUGGINGFACE,
            refresh_cadence_seconds=3600,
            last_success_at=now - timedelta(days=2),
            last_run_at=now,
            status="active",
        )
    ]
    stub_session.set_rows(rows)
    resp = client.get(f"/v1/sources/{SourcePlatform.HUGGINGFACE.value}/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "stale"


def test_source_health_reports_failing_for_disabled_source(
    client: TestClient, stub_session: StubSession
) -> None:
    rows = [_source(platform=SourcePlatform.HUGGINGFACE, status="failing")]
    stub_session.set_rows(rows)
    resp = client.get(f"/v1/sources/{SourcePlatform.HUGGINGFACE.value}/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "failing"
