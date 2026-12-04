"""M6i CLI ingestion job for scout cards, Postgres metadata, and Qdrant vectors."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import uuid
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol

import httpx

from jobs.ingestion.config import Settings
from libs.schemas.cards import EvidenceItem, IdeaCard
from services.kb.src.embedder import Embedder, create_embedder
from services.kb.src.store import (
    MetadataRepository,
    QdrantVectorStore,
    SQLAlchemyMetadataRepository,
    VectorPoint,
    VectorStore,
)
from services.scouts.src.config import Settings as ScoutSettings
from services.scouts.src.models import ScoutItem, stable_id
from services.scouts.src.runner import DEFAULT_FIXTURE, ScoutRunner, canonical_url

IngestionSource = Literal["fixture", "live"]


class ScoutRunnerProtocol(Protocol):
    """Injectable scout runner interface for fixture and live collection."""

    async def run(
        self, query: str, *, fixture: Path | None = None
    ) -> list[ScoutItem]: ...


@dataclass(frozen=True)
class IngestionSummary:
    """JSON-ready counts for a completed ingestion batch."""

    ingested_cards: int
    ingested_evidence: int
    by_platform: dict[str, int]
    duplicates_skipped: int


def chunk_text(text: str, *, max_chars: int = 500, overlap: int = 50) -> list[str]:
    """Split card text into deterministic, bounded evidence excerpts."""
    if max_chars <= 0 or overlap < 0 or overlap >= max_chars:
        raise ValueError("chunk limits must satisfy max_chars > overlap >= 0")
    normalized = " ".join(text.split())
    if not normalized:
        return []
    chunks: list[str] = []
    start = 0
    while start < len(normalized):
        end = min(start + max_chars, len(normalized))
        if end < len(normalized):
            boundary = normalized.rfind(" ", start, end)
            if boundary > start:
                end = boundary
        excerpt = normalized[start:end].strip()
        if excerpt and excerpt not in chunks:
            chunks.append(excerpt)
        if end >= len(normalized):
            break
        start = max(start + 1, end - overlap)
    return chunks


def _published_epoch(card: IdeaCard) -> float:
    date_text = card.published_at or card.fetched_at
    try:
        published = datetime.fromisoformat(date_text.replace("Z", "+00:00"))
    except ValueError:
        published = datetime.now(UTC)
    if published.tzinfo is None:
        published = published.replace(tzinfo=UTC)
    return published.timestamp()


class IngestionJob:
    """Generate evidence chunks and persist cards/vectors through injected adapters."""

    def __init__(
        self,
        scout_runner: ScoutRunnerProtocol,
        metadata_repository: MetadataRepository,
        vector_store: VectorStore,
        embedder: Embedder,
        *,
        fixture_path: Path = DEFAULT_FIXTURE,
    ) -> None:
        self._scout_runner = scout_runner
        self._metadata = metadata_repository
        self._vectors = vector_store
        self._embedder = embedder
        self._fixture_path = fixture_path

    @staticmethod
    def _fixture_variations(seeds: Sequence[ScoutItem], target: int) -> list[ScoutItem]:
        if not seeds:
            raise ValueError("Fixture source did not contain any seed cards")
        variations: list[ScoutItem] = []
        contexts = (
            "A small software team is looking for a practical way to reduce recurring "
            "manual work.",
            "Builders compare lightweight workflows that fit into existing development tools.",
            "The signal highlights an unmet need around reliability and team productivity.",
            "Maintainers discuss trade-offs between automation, setup effort, and cost.",
        )
        for index in range(target):
            seed = seeds[index % len(seeds)]
            variation = index // len(seeds) + 1
            source = seed.card.source
            title = f"{seed.card.name} — synthetic fixture variation {variation}"
            text = (
                f"Synthetic fixture variation {variation} derived from the "
                f"{source} seed signal: {seed.card.text} {contexts[index % len(contexts)]}"
            )
            card_id = stable_id("card_fixture", source, str(index), text)
            slug = "".join(
                character.casefold() if character.isalnum() else "-"
                for character in seed.card.name
            ).strip("-")
            url = f"https://fixture.invalid/{source}/{slug}/{index + 1}"
            card = seed.card.model_copy(
                update={
                    "id": card_id,
                    "name": title[:255],
                    "summary": text[:500],
                    "problem": text[:2000],
                    "customer": f"{seed.card.customer} (synthetic fixture)",
                    "niche_tags": list(
                        dict.fromkeys([*seed.card.niche_tags, "synthetic-fixture"])
                    ),
                    "url": url,
                    "text": text[:8000],
                }
            )
            variations.append(ScoutItem(card=card, evidence=seed.evidence))
        return variations

    @staticmethod
    def _deduplicate(items: Sequence[ScoutItem]) -> tuple[list[IdeaCard], int]:
        unique: list[IdeaCard] = []
        seen_urls: set[str] = set()
        seen_content: set[str] = set()
        duplicates = 0
        for item in items:
            canonical = canonical_url(item.card.url)
            content_hash = hashlib.sha256(
                " ".join(item.card.text.casefold().split()).encode("utf-8")
            ).hexdigest()
            if canonical in seen_urls or content_hash in seen_content:
                duplicates += 1
                continue
            seen_urls.add(canonical)
            seen_content.add(content_hash)
            unique.append(item.card)
        return unique, duplicates

    def _points(self, cards: Sequence[IdeaCard]) -> list[VectorPoint]:
        points: list[VectorPoint] = []
        for card in cards:
            for index, quote in enumerate(chunk_text(card.text)):
                evidence_id = stable_id("ev_ingest", card.id, str(index), quote)
                evidence = EvidenceItem(
                    evidence_id=evidence_id,
                    card_id=card.id,
                    quote=quote,
                    source=card.source,
                    url=card.url,
                    retrieved_at=card.fetched_at,
                )
                payload = {
                    **evidence.model_dump(mode="json"),
                    "published_epoch": _published_epoch(card),
                    "niche": card.niche_tags[0] if card.niche_tags else "general",
                    "niche_tags": [tag.casefold() for tag in card.niche_tags],
                }
                points.append(
                    VectorPoint(
                        id=evidence_id,
                        vector=self._embedder.embed(quote),
                        payload=payload,
                    )
                )
        return points

    async def run(
        self,
        *,
        source: IngestionSource,
        target: int,
        query: str = "startup ideas, developer tools, and unmet customer problems",
    ) -> IngestionSummary:
        """Collect, deduplicate, embed, and upsert one ingestion batch."""
        if target <= 0:
            raise ValueError("target must be greater than zero")
        if source == "fixture":
            seed_items = await self._scout_runner.run(
                query,
                fixture=self._fixture_path,
            )
            candidates = self._fixture_variations(seed_items, target)
        elif source == "live":
            candidates = await self._scout_runner.run(query)
            candidates = candidates[:target]
        else:
            raise ValueError(f"Unsupported ingestion source: {source}")

        cards, duplicates = self._deduplicate(candidates)
        points = self._points(cards)
        run_id = str(uuid.uuid4())
        self._vectors.ensure_collection()
        for start in range(0, len(points), 256):
            self._vectors.upsert_points(points[start : start + 256])
        self._metadata.upsert_cards(cards)
        self._metadata.record_ingestion_run(
            run_id=run_id,
            source=source,
            added=len(cards),
            dropped=duplicates,
        )
        by_platform: dict[str, int] = {}
        for card in cards:
            by_platform[card.source] = by_platform.get(card.source, 0) + 1
        return IngestionSummary(
            ingested_cards=len(cards),
            ingested_evidence=len(points),
            by_platform=by_platform,
            duplicates_skipped=duplicates,
        )


async def _run_cli(args: argparse.Namespace) -> IngestionSummary:
    settings = Settings.from_env()
    if not settings.database_url:
        raise RuntimeError("DATABASE_URL must be configured for ingestion")
    if not settings.qdrant_url:
        raise RuntimeError("QDRANT_URL must be configured for ingestion")
    embedder = create_embedder(settings.embedding_model)
    metadata = SQLAlchemyMetadataRepository.from_url(settings.database_url)
    vectors = QdrantVectorStore(
        url=settings.qdrant_url,
        collection=settings.qdrant_collection,
        dimension=embedder.dimension,
    )
    scout_settings = ScoutSettings.from_env()
    target = args.target if args.target is not None else settings.target_card_count

    if args.source == "fixture":
        runner: ScoutRunnerProtocol = ScoutRunner(None, scout_settings)
        job = IngestionJob(runner, metadata, vectors, embedder)
        return await job.run(source="fixture", target=target, query=args.query)

    async with httpx.AsyncClient(follow_redirects=False) as client:
        runner = ScoutRunner(client, scout_settings)
        job = IngestionJob(runner, metadata, vectors, embedder)
        return await job.run(source="live", target=target, query=args.query)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point: python -m jobs.ingestion.ingest --source fixture|live."""
    parser = argparse.ArgumentParser(description="Ingest scout cards into the M6 knowledge base")
    parser.add_argument("--source", required=True, choices=("fixture", "live"))
    parser.add_argument("--target", type=int, default=None)
    parser.add_argument(
        "--query",
        default="startup ideas, developer tools, and unmet customer problems",
    )
    args = parser.parse_args(argv)
    summary = asyncio.run(_run_cli(args))
    print(json.dumps(asdict(summary), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
