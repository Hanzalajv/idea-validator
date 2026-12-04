"""Offline tests for ingestion deduplication, persistence, and fixture scale."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

import pytest

from jobs.ingestion import ingest as ingestion_cli
from jobs.ingestion.ingest import IngestionJob, IngestionSummary, chunk_text
from libs.schemas.cards import IdeaCard
from services.kb.src.embedder import HashEmbedder
from services.kb.src.store import SearchFilters, VectorHit, VectorPoint
from services.scouts.src.config import Settings as ScoutSettings
from services.scouts.src.models import ScoutItem, ScoutSource, make_item
from services.scouts.src.runner import ScoutRunner


class InMemoryMetadataRepository:
    def __init__(self) -> None:
        self.cards: list[IdeaCard] = []
        self.runs: list[tuple[str, str, int, int]] = []

    def health_check(self) -> None:
        return None

    def matching_urls(self, filters: SearchFilters) -> set[str]:
        _ = filters
        return {card.url for card in self.cards}

    def upsert_cards(self, cards: Sequence[IdeaCard]) -> None:
        self.cards.extend(cards)

    def record_ingestion_run(
        self, run_id: str, source: str, added: int, dropped: int
    ) -> None:
        self.runs.append((run_id, source, added, dropped))


class InMemoryVectorStore:
    def __init__(self) -> None:
        self.collection_ready = False
        self.points: list[VectorPoint] = []

    def health_check(self) -> None:
        return None

    def ensure_collection(self) -> None:
        self.collection_ready = True

    def search(
        self, vector: list[float], limit: int, filters: SearchFilters
    ) -> list[VectorHit]:
        _ = (vector, limit, filters)
        return []

    def upsert_points(self, points: Sequence[VectorPoint]) -> None:
        self.points.extend(points)


class StaticRunner:
    def __init__(self, items: list[ScoutItem]) -> None:
        self.items = items

    async def run(
        self, query: str, *, fixture: Path | None = None
    ) -> list[ScoutItem]:
        _ = (query, fixture)
        return self.items


def _item(url: str, text: str, *, source: ScoutSource = "reddit") -> ScoutItem:
    return make_item(
        source=source,
        title=text,
        description=text,
        customer="developers",
        tags=["testing"],
        url=url,
        published_at="2026-12-03T00:00:00Z",
        fetched_at="2026-12-04T00:00:00Z",
    )


@pytest.mark.asyncio
async def test_ingestion_deduplicates_and_upserts_metadata_and_vectors() -> None:
    duplicate_a = _item("https://example.com/story?utm_source=reddit", "Same story")
    duplicate_b = _item("https://example.com/story", "Same story")
    metadata = InMemoryMetadataRepository()
    vectors = InMemoryVectorStore()
    job = IngestionJob(
        StaticRunner([duplicate_a, duplicate_b]),
        metadata,
        vectors,
        HashEmbedder(),
    )

    result = await job.run(source="live", target=10)

    assert result == IngestionSummary(
        ingested_cards=1,
        ingested_evidence=1,
        by_platform={"reddit": 1},
        duplicates_skipped=1,
    )
    assert vectors.collection_ready
    assert len(metadata.cards) == 1
    assert len(vectors.points) == 1
    assert metadata.runs[0][2:] == (1, 1)


@pytest.mark.asyncio
async def test_fixture_expands_to_1500_unique_cards_across_platforms() -> None:
    runner = ScoutRunner(None, ScoutSettings(rate_limit_rps=1000.0))
    metadata = InMemoryMetadataRepository()
    vectors = InMemoryVectorStore()
    job = IngestionJob(runner, metadata, vectors, HashEmbedder())

    result = await job.run(source="fixture", target=1500)

    assert result.ingested_cards == 1500
    assert result.ingested_evidence >= 1500
    assert set(result.by_platform) == {"reddit", "hackernews", "github"}
    assert sum(result.by_platform.values()) == 1500
    assert len({card.id for card in metadata.cards}) == 1500
    assert len({card.url for card in metadata.cards}) == 1500
    assert len(vectors.points) == result.ingested_evidence


def test_chunk_text_bounds_and_preserves_quote_content() -> None:
    text = " ".join(f"word{index}" for index in range(300))
    chunks = chunk_text(text, max_chars=120, overlap=20)
    assert len(chunks) > 1
    assert all(0 < len(chunk) <= 120 for chunk in chunks)
    assert chunks[0].startswith("word0")


def test_ingestion_cli_prints_a_json_summary(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    async def fake_run(_args: argparse.Namespace) -> IngestionSummary:
        return IngestionSummary(
            ingested_cards=1500,
            ingested_evidence=1500,
            by_platform={"reddit": 500, "hackernews": 500, "github": 500},
            duplicates_skipped=0,
        )

    monkeypatch.setattr(ingestion_cli, "_run_cli", fake_run)
    assert ingestion_cli.main(["--source", "fixture", "--target", "1500"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["ingested_cards"] == 1500
    assert result["duplicates_skipped"] == 0
