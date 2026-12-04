"""Vector search, Postgres metadata filtering, and persistence adapters."""

from __future__ import annotations

import math
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from qdrant_client import QdrantClient, models
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, sessionmaker

from libs.db.models import Card, CardSource, IngestionRun
from libs.db.session import get_engine
from libs.schemas.cards import EvidenceItem, IdeaCard
from services.kb.src.embedder import Embedder

_POINT_NAMESPACE = uuid.UUID("89458ed4-690f-4f90-b2d0-5d05d58d9901")


@dataclass(frozen=True)
class SearchFilters:
    """Normalized metadata filters shared by Qdrant and Postgres."""

    sources: tuple[str, ...] = ()
    max_age_days: float | None = None
    niche: str | None = None


@dataclass(frozen=True)
class VectorPoint:
    """A stable vector-store point with its source metadata payload."""

    id: str
    vector: list[float]
    payload: dict[str, Any]


@dataclass(frozen=True)
class VectorHit:
    """A ranked vector-store point returned from a query."""

    id: str
    score: float
    payload: dict[str, Any]


class MetadataRepository(Protocol):
    """Injectable Postgres metadata repository contract."""

    def health_check(self) -> None: ...

    def matching_urls(self, filters: SearchFilters) -> set[str]: ...

    def upsert_cards(self, cards: Sequence[IdeaCard]) -> None: ...

    def record_ingestion_run(
        self, run_id: str, source: str, added: int, dropped: int
    ) -> None: ...


class VectorStore(Protocol):
    """Injectable Qdrant/vector repository contract."""

    def health_check(self) -> None: ...

    def ensure_collection(self) -> None: ...

    def search(
        self, vector: list[float], limit: int, filters: SearchFilters
    ) -> list[VectorHit]: ...

    def upsert_points(self, points: Sequence[VectorPoint]) -> None: ...


def normalize_filters(raw: Mapping[str, Any]) -> SearchFilters:
    """Parse accepted platform, recency, and niche/tag search filters."""
    source_value = raw.get("source", raw.get("platform"))
    if source_value is None:
        sources: tuple[str, ...] = ()
    elif isinstance(source_value, str):
        sources = (source_value.strip().casefold(),)
    elif isinstance(source_value, list) and all(
        isinstance(value, str) for value in source_value
    ):
        sources = tuple(sorted({value.strip().casefold() for value in source_value}))
    else:
        raise ValueError("source/platform filter must be a string or list of strings")
    if any(not source for source in sources):
        raise ValueError("source/platform filter values must not be empty")

    max_age = raw.get("max_age_days")
    if max_age is None and raw.get("max_age_hours") is not None:
        max_age = float(raw["max_age_hours"]) / 24.0
    if max_age is not None:
        if isinstance(max_age, bool) or not isinstance(max_age, (int, float)):
            raise ValueError("max_age_days must be numeric")
        max_age = float(max_age)
        if not math.isfinite(max_age) or max_age <= 0.0:
            raise ValueError("max_age_days must be a finite number greater than zero")

    niche_value = raw.get("niche", raw.get("tag"))
    if niche_value is not None and not isinstance(niche_value, str):
        raise ValueError("niche/tag filter must be a string")
    niche = niche_value.strip().casefold() if isinstance(niche_value, str) else None
    if niche == "":
        raise ValueError("niche/tag filter must not be empty")
    return SearchFilters(sources=sources, max_age_days=max_age, niche=niche)


def _published_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if result.tzinfo is None:
        return result.replace(tzinfo=UTC)
    return result.astimezone(UTC)


class SQLAlchemyMetadataRepository:
    """SQLAlchemy adapter over the shared cards, card_sources, and ingestion_runs tables."""

    def __init__(self, session_factory: Callable[[], Session]) -> None:
        self._session_factory = session_factory

    @classmethod
    def from_url(cls, database_url: str) -> SQLAlchemyMetadataRepository:
        if not database_url.strip():
            raise ValueError("DATABASE_URL must be configured")
        engine = get_engine(database_url)
        factory = sessionmaker(
            autocommit=False,
            autoflush=False,
            bind=engine,
        )
        return cls(factory)

    def health_check(self) -> None:
        session = self._session_factory()
        try:
            session.execute(text("SELECT 1"))
        finally:
            session.close()

    def matching_urls(self, filters: SearchFilters) -> set[str]:
        statement = select(CardSource.url).join(Card, Card.id == CardSource.card_id)
        if filters.sources:
            statement = statement.where(func.lower(CardSource.platform).in_(filters.sources))
        if filters.max_age_days is not None:
            cutoff = datetime.now(UTC) - timedelta(days=filters.max_age_days)
            statement = statement.where(
                func.coalesce(CardSource.published_at, CardSource.fetched_at) >= cutoff
            )
        if filters.niche:
            statement = statement.where(
                func.lower(Card.niche).like(f"%|{filters.niche}|%")
            )
        session = self._session_factory()
        try:
            return set(session.scalars(statement).all())
        finally:
            session.close()

    def upsert_cards(self, cards: Sequence[IdeaCard]) -> None:
        session = self._session_factory()
        try:
            for card in cards:
                row = session.get(Card, card.id)
                if row is None:
                    row = Card(id=card.id)
                    session.add(row)
                row.name = card.name[:255]
                row.one_liner = card.summary
                row.problem = card.problem
                row.customer = card.customer
                row.niche = _niche_value(card.niche_tags)
                row.stage = card.stage
                row.funding_usd = card.funding_usd
                row.text = card.text

                source = session.scalar(
                    select(CardSource).where(CardSource.url == card.url)
                )
                if source is None:
                    source = CardSource(card_id=card.id, platform=card.source, url=card.url)
                    session.add(source)
                source.card_id = card.id
                source.platform = card.source
                source.published_at = _published_datetime(card.published_at)
                fetched_at = _published_datetime(card.fetched_at)
                if fetched_at is not None:
                    source.fetched_at = fetched_at
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def record_ingestion_run(
        self, run_id: str, source: str, added: int, dropped: int
    ) -> None:
        session = self._session_factory()
        try:
            row = session.get(IngestionRun, run_id)
            if row is None:
                row = IngestionRun(run_id=run_id, source=source)
                session.add(row)
            row.source = source
            row.added = added
            row.dropped = dropped
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


class QdrantVectorStore:
    """Qdrant adapter using payload filters and deterministic evidence point IDs."""

    def __init__(
        self,
        *,
        url: str,
        collection: str,
        dimension: int,
        client: QdrantClient | None = None,
    ) -> None:
        self._collection = collection
        self._dimension = dimension
        self._client = client or (QdrantClient(url=url) if url else None)

    def _require_client(self) -> QdrantClient:
        if self._client is None:
            raise RuntimeError("QDRANT_URL must be configured")
        return self._client

    def health_check(self) -> None:
        self._require_client().get_collections()

    def ensure_collection(self) -> None:
        client = self._require_client()
        if not client.collection_exists(self._collection):
            client.create_collection(
                collection_name=self._collection,
                vectors_config=models.VectorParams(
                    size=self._dimension,
                    distance=models.Distance.COSINE,
                ),
            )

    @staticmethod
    def _qdrant_filter(filters: SearchFilters) -> models.Filter | None:
        conditions: list[models.FieldCondition] = []
        if len(filters.sources) == 1:
            conditions.append(
                models.FieldCondition(
                    key="source",
                    match=models.MatchValue(value=filters.sources[0]),
                )
            )
        elif filters.sources:
            conditions.append(
                models.FieldCondition(
                    key="source",
                    match=models.MatchAny(any=list(filters.sources)),
                )
            )
        if filters.niche:
            conditions.append(
                models.FieldCondition(
                    key="niche_tags",
                    match=models.MatchValue(value=filters.niche),
                )
            )
        if filters.max_age_days is not None:
            earliest = datetime.now(UTC).timestamp() - filters.max_age_days * 86400.0
            conditions.append(
                models.FieldCondition(
                    key="published_epoch",
                    range=models.Range(gte=earliest),
                )
            )
        return models.Filter(must=conditions) if conditions else None

    def search(
        self, vector: list[float], limit: int, filters: SearchFilters
    ) -> list[VectorHit]:
        response = self._require_client().query_points(
            collection_name=self._collection,
            query=vector,
            query_filter=self._qdrant_filter(filters),
            limit=limit,
            with_payload=True,
        )
        return [
            VectorHit(
                id=str(point.id),
                score=float(point.score or 0.0),
                payload=dict(point.payload or {}),
            )
            for point in response.points
        ]

    @staticmethod
    def _point_id(value: str) -> str:
        try:
            return str(uuid.UUID(value))
        except ValueError:
            return str(uuid.uuid5(_POINT_NAMESPACE, value))

    def upsert_points(self, points: Sequence[VectorPoint]) -> None:
        if not points:
            return
        self._require_client().upsert(
            collection_name=self._collection,
            points=[
                models.PointStruct(
                    id=self._point_id(point.id),
                    vector=point.vector,
                    payload=point.payload,
                )
                for point in points
            ],
            wait=True,
        )


class KnowledgeBaseStore:
    """Hybrid Qdrant search constrained by current Postgres source metadata."""

    def __init__(
        self,
        metadata: MetadataRepository,
        vectors: VectorStore,
        embedder: Embedder,
    ) -> None:
        self._metadata = metadata
        self._vectors = vectors
        self._embedder = embedder

    def search(
        self, query: str, top_k: int, raw_filters: Mapping[str, Any]
    ) -> list[EvidenceItem]:
        if not query.strip():
            raise ValueError("Search query must not be empty")
        filters = normalize_filters(raw_filters)
        allowed_urls = self._metadata.matching_urls(filters)
        if not allowed_urls:
            return []
        query_vector = self._embedder.embed(query)
        if not any(query_vector):
            raise ValueError("Search query must contain at least one word")
        hits = self._vectors.search(
            query_vector,
            limit=min(max(top_k * 10, 100), 5000),
            filters=filters,
        )
        results: list[EvidenceItem] = []
        for hit in hits:
            if hit.payload.get("url") not in allowed_urls:
                continue
            item = EvidenceItem.model_validate(
                {
                    "evidence_id": hit.payload.get("evidence_id"),
                    "card_id": hit.payload.get("card_id"),
                    "quote": hit.payload.get("quote"),
                    "source": hit.payload.get("source"),
                    "url": hit.payload.get("url"),
                    "retrieved_at": hit.payload.get("retrieved_at"),
                }
            )
            results.append(item)
            if len(results) >= top_k:
                break
        return results


class UnavailableMetadataRepository:
    """Explicit unconfigured database adapter used until a URL is provided."""

    def health_check(self) -> None:
        raise RuntimeError("DATABASE_URL must be configured")

    def matching_urls(self, filters: SearchFilters) -> set[str]:
        _ = filters
        raise RuntimeError("DATABASE_URL must be configured")

    def upsert_cards(self, cards: Sequence[IdeaCard]) -> None:
        _ = cards
        raise RuntimeError("DATABASE_URL must be configured")

    def record_ingestion_run(
        self, run_id: str, source: str, added: int, dropped: int
    ) -> None:
        _ = (run_id, source, added, dropped)
        raise RuntimeError("DATABASE_URL must be configured")


def _niche_value(tags: Sequence[str]) -> str:
    value = "|"
    for tag in tags:
        normalized = tag.strip().casefold().replace("|", " ")
        if not normalized:
            continue
        candidate = f"{value}{normalized}|"
        if len(candidate) > 128:
            break
        value = candidate
    return value
