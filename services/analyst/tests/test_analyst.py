from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from services.analyst.src.config import Settings
from services.analyst.src.main import create_app
from services.analyst.src.models import AnalystRecord
from services.analyst.src.repository import AnalystRepository


class FakeAnalystRepository:
    def __init__(self, records: list[AnalystRecord], *, healthy: bool = True) -> None:
        self.records = records
        self.healthy = healthy

    def health_check(self) -> None:
        if not self.healthy:
            raise RuntimeError("repository unavailable")

    def list_cards(self) -> list[AnalystRecord]:
        return self.records


def _records() -> list[AnalystRecord]:
    now = datetime.now(UTC)
    records: list[AnalystRecord] = []
    topics = (
        (
            "ci",
            "CI pipeline",
            "Teams lose hours triaging flaky tests and failed builds.",
        ),
        (
            "invoicing",
            "Invoice workflow",
            "Small businesses manually chase late invoices and payment errors.",
        ),
    )
    for topic_index, (tag, name, problem) in enumerate(topics):
        for platform_index, platform in enumerate(("reddit", "hackernews", "github")):
            for variation in range(3):
                suffix = f"{topic_index}-{platform_index}-{variation}"
                records.append(
                    AnalystRecord(
                        card_id=f"card-{suffix}",
                        name=name,
                        summary=problem,
                        problem=problem,
                        customer="Small software teams",
                        niche_tags=(tag,),
                        source=platform,
                        url=f"https://example.invalid/{suffix}",
                        published_at=now - timedelta(days=platform_index + variation),
                        fetched_at=now,
                        text=problem,
                        evidence_ids=(f"evidence-{suffix}",),
                    )
                )
    return records


def _client(
    records: list[AnalystRecord], *, healthy: bool = True, min_niche_cards: int = 3
) -> TestClient:
    repository: AnalystRepository = FakeAnalystRepository(records, healthy=healthy)
    app = create_app(
        Settings(min_niche_cards=min_niche_cards),
        repository=repository,
    )
    return TestClient(app)


def test_niches_return_ranked_contract_with_real_evidence() -> None:
    records = _records()
    expected_evidence = {item for record in records for item in record.evidence_ids}
    with _client(records) as client:
        response = client.get("/niches")

    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {"niches"}
    niches = payload["niches"]
    assert len(niches) == 2
    required_mock_fields = {
        "id",
        "name",
        "size",
        "trend_slope",
        "trend_label",
        "status",
        "gaps",
    }
    required_analytics_fields = {
        "trend_signal",
        "card_count",
        "freshness_score",
        "platform_diversity",
        "evidence_ids",
    }
    for niche in niches:
        assert required_mock_fields | required_analytics_fields <= set(niche)
        assert niche["gaps"]
        assert niche["trend_label"] in {"breakout", "rising", "steady", "declining"}
        assert niche["evidence_ids"]
        assert set(niche["evidence_ids"]) <= expected_evidence
        assert niche["card_count"] == niche["size"] == 9
        assert niche["platform_diversity"] == 3
    assert niches[0]["pain_intensity"] >= niches[1]["pain_intensity"]


def test_niche_source_and_platform_filters() -> None:
    with _client(_records()) as client:
        too_many_sources = client.get("/niches?min_sources=10")
        one_platform = client.get("/niches?platform=github")

    assert too_many_sources.status_code == 200
    assert too_many_sources.json()["niches"] == []
    assert one_platform.status_code == 200
    assert len(one_platform.json()["niches"]) == 2
    assert all(niche["platform_diversity"] == 1 for niche in one_platform.json()["niches"])


def test_health_and_readiness_statuses() -> None:
    with _client(_records()) as healthy_client:
        assert healthy_client.get("/health").json() == {"status": "ok"}
        assert healthy_client.get("/ready").json() == {"status": "ready"}

    with _client(_records(), healthy=False) as unhealthy_client:
        assert unhealthy_client.get("/ready").status_code == 503
