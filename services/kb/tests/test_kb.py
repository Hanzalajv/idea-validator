"""Offline tests for M6 vector retrieval and metadata filtering."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.engine import Engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from libs.db.models import Base
from libs.schemas.api import SearchResponse
from libs.schemas.cards import IdeaCard
from services.kb.src.config import Settings
from services.kb.src.embedder import HashEmbedder
from services.kb.src.main import create_app
from services.kb.src.store import (
    SearchFilters,
    SQLAlchemyMetadataRepository,
    VectorHit,
    VectorPoint,
)


@compiles(UUID, "sqlite")
def _compile_uuid_sqlite(_type: Any, _compiler: Any, **_kw: Any) -> str:
    return "CHAR(36)"


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(_type: Any, _compiler: Any, **_kw: Any) -> str:
    return "JSON"


def _engine() -> Engine:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    return engine


class InMemoryVectorStore:
    def __init__(self) -> None:
        self.points: list[VectorPoint] = []
        self.fail_health = False

    def health_check(self) -> None:
        if self.fail_health:
            raise RuntimeError("vector store unavailable")

    def ensure_collection(self) -> None:
        return None

    def search(
        self, vector: list[float], limit: int, filters: SearchFilters
    ) -> list[VectorHit]:
        _ = filters
        query_norm = sum(value * value for value in vector) ** 0.5
        scored: list[VectorHit] = []
        for point in self.points:
            dot = sum(
                left * right
                for left, right in zip(vector, point.vector, strict=True)
            )
            point_norm = sum(value * value for value in point.vector) ** 0.5
            score = dot / (query_norm * point_norm) if query_norm and point_norm else 0.0
            scored.append(VectorHit(id=point.id, score=score, payload=point.payload))
        return sorted(scored, key=lambda hit: hit.score, reverse=True)[:limit]

    def upsert_points(self, points: Sequence[VectorPoint]) -> None:
        self.points.extend(points)


class ReadyMetadataRepository:
    def __init__(self, fail_health: bool = False) -> None:
        self.fail_health = fail_health

    def health_check(self) -> None:
        if self.fail_health:
            raise RuntimeError("database unavailable")

    def matching_urls(self, filters: SearchFilters) -> set[str]:
        _ = filters
        return set()

    def upsert_cards(self, cards: Sequence[IdeaCard]) -> None:
        _ = cards

    def record_ingestion_run(
        self, run_id: str, source: str, added: int, dropped: int
    ) -> None:
        _ = (run_id, source, added, dropped)


def _card(
    card_id: str,
    *,
    source: str,
    tag: str,
    published_at: datetime,
    text: str,
) -> IdeaCard:
    timestamp = published_at.isoformat().replace("+00:00", "Z")
    return IdeaCard(
        id=card_id,
        name=f"Card {card_id}",
        summary=text,
        problem=text,
        customer="developers",
        niche_tags=[tag],
        stage="launched",
        source=source,
        url=f"https://example.com/{card_id}",
        published_at=timestamp,
        fetched_at=timestamp,
        text=text,
    )


def _vector_point(card: IdeaCard, embedder: HashEmbedder) -> VectorPoint:
    evidence_id = f"ev_{card.id}"
    return VectorPoint(
        id=evidence_id,
        vector=embedder.embed(card.text),
        payload={
            "evidence_id": evidence_id,
            "card_id": card.id,
            "quote": card.text,
            "source": card.source,
            "url": card.url,
            "retrieved_at": card.fetched_at,
            "published_epoch": datetime.fromisoformat(
                (card.published_at or card.fetched_at).replace("Z", "+00:00")
            ).timestamp(),
            "niche_tags": card.niche_tags,
        },
    )


def test_search_returns_ranked_schema_valid_evidence_and_filters_metadata() -> None:
    engine = _engine()
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    repository = SQLAlchemyMetadataRepository(factory)
    vectors = InMemoryVectorStore()
    embedder = HashEmbedder()
    now = datetime.now(UTC)
    cards = [
        _card(
            "recent_reddit",
            source="reddit",
            tag="testing",
            published_at=now - timedelta(days=1),
            text="Developers need reliable flaky test tracking.",
        ),
        _card(
            "old_reddit",
            source="reddit",
            tag="testing",
            published_at=now - timedelta(days=90),
            text="Old report about flaky test tracking.",
        ),
        _card(
            "recent_github",
            source="github",
            tag="testing",
            published_at=now - timedelta(days=2),
            text="Open source flaky test tracking tool.",
        ),
        _card(
            "recent_reddit_other_tag",
            source="reddit",
            tag="fundraising",
            published_at=now - timedelta(days=1),
            text="Developers need reliable flaky test tracking for fundraising.",
        ),
    ]
    repository.upsert_cards(cards)
    vectors.upsert_points([_vector_point(card, embedder) for card in cards])
    client = TestClient(
        create_app(
            Settings(),
            metadata_repository=repository,
            vector_store=vectors,
            embedder=embedder,
        )
    )

    ranked_response = client.post(
        "/search",
        json={"query": cards[0].text, "top_k": 4, "filters": {}},
    )
    assert ranked_response.status_code == 200
    ranked = SearchResponse.model_validate(ranked_response.json())
    assert ranked.items[0].card_id == "recent_reddit"

    response = client.post(
        "/search",
        json={
            "query": "flaky test tracking",
            "top_k": 10,
            "filters": {
                "platform": "reddit",
                "max_age_days": 30,
                "tag": "testing",
            },
        },
    )

    assert response.status_code == 200
    result = SearchResponse.model_validate(response.json())
    assert [item.card_id for item in result.items] == ["recent_reddit"]
    assert result.items[0].source == "reddit"
    engine.dispose()


@pytest.mark.parametrize(
    ("metadata_fails", "vectors_fail", "detail"),
    [
        (False, False, None),
        (True, False, "Postgres"),
        (False, True, "Qdrant"),
    ],
)
def test_ready_checks_postgres_and_qdrant(
    metadata_fails: bool, vectors_fail: bool, detail: str | None
) -> None:
    repository = ReadyMetadataRepository(fail_health=metadata_fails)
    vectors = InMemoryVectorStore()
    vectors.fail_health = vectors_fail
    client = TestClient(
        create_app(
            Settings(),
            metadata_repository=repository,
            vector_store=vectors,
        )
    )

    response = client.get("/ready")
    if detail is None:
        assert response.status_code == 200
        assert response.json() == {"status": "ready"}
    else:
        assert response.status_code == 503
        assert detail in response.json()["detail"]
