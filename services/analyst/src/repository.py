"""Injectable Postgres and Qdrant access for the M7 analyst."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from typing import Protocol
from uuid import UUID

from qdrant_client import QdrantClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from libs.db.models import Card, CardSource
from libs.db.session import get_engine
from services.analyst.src.config import Settings
from services.analyst.src.models import AnalystRecord


class AnalystRepository(Protocol):
    """Read-only repository contract consumed by the service."""

    def health_check(self) -> None: ...

    def list_cards(self) -> list[AnalystRecord]: ...


class UnavailableAnalystRepository:
    """Repository placeholder used until production dependencies are configured."""

    def health_check(self) -> None:
        raise RuntimeError("DATABASE_URL and QDRANT_URL must be configured")

    def list_cards(self) -> list[AnalystRecord]:
        raise RuntimeError("DATABASE_URL and QDRANT_URL must be configured")


class SQLQdrantAnalystRepository:
    """Join card/source metadata from Postgres with evidence IDs from Qdrant."""

    def __init__(
        self,
        session_factory: Callable[[], Session],
        qdrant_client: QdrantClient,
        collection: str,
    ) -> None:
        self._session_factory = session_factory
        self._qdrant_client = qdrant_client
        self._collection = collection

    @classmethod
    def from_settings(cls, settings: Settings) -> SQLQdrantAnalystRepository:
        if not settings.database_url:
            raise ValueError("DATABASE_URL must be configured")
        if not settings.qdrant_url:
            raise ValueError("QDRANT_URL must be configured")
        engine = get_engine(settings.database_url)
        factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
        return cls(
            factory,
            QdrantClient(url=settings.qdrant_url),
            settings.qdrant_collection,
        )

    def health_check(self) -> None:
        session = self._session_factory()
        try:
            session.execute(text("SELECT 1"))
        finally:
            session.close()
        self._qdrant_client.get_collections()
        if not self._qdrant_client.collection_exists(self._collection):
            raise RuntimeError(f"Qdrant collection {self._collection!r} is unavailable")

    def list_cards(self) -> list[AnalystRecord]:
        evidence_by_card_url: dict[tuple[str, str], set[str]] = defaultdict(set)
        offset: str | int | UUID | None = None
        while True:
            points, next_offset = self._qdrant_client.scroll(
                collection_name=self._collection,
                limit=512,
                offset=offset,
                with_payload=True,
                with_vectors=False,
            )
            for point in points:
                payload = point.payload or {}
                card_id = payload.get("card_id")
                url = payload.get("url")
                evidence_id = payload.get("evidence_id")
                if (
                    isinstance(card_id, str)
                    and isinstance(url, str)
                    and isinstance(evidence_id, str)
                ):
                    evidence_by_card_url[(card_id, url)].add(evidence_id)
            if next_offset is None:
                break
            offset = next_offset

        statement = (
            select(
                Card.id,
                Card.name,
                Card.one_liner,
                Card.problem,
                Card.customer,
                Card.niche,
                Card.text,
                CardSource.platform,
                CardSource.url,
                CardSource.published_at,
                CardSource.fetched_at,
            )
            .join(CardSource, CardSource.card_id == Card.id)
            .order_by(Card.id, CardSource.url)
        )
        session = self._session_factory()
        try:
            rows = session.execute(statement).all()
        finally:
            session.close()

        records: list[AnalystRecord] = []
        for row in rows:
            (
                card_id,
                name,
                summary,
                problem,
                customer,
                niche,
                card_text,
                platform,
                url,
                published_at,
                fetched_at,
            ) = row
            evidence_ids = tuple(sorted(evidence_by_card_url.get((card_id, url), set())))
            if not evidence_ids:
                continue
            tags = tuple(
                tag.strip()
                for tag in (niche or "").strip("|").split("|")
                if tag.strip()
            )
            records.append(
                AnalystRecord(
                    card_id=card_id,
                    name=name,
                    summary=summary,
                    problem=problem,
                    customer=customer,
                    niche_tags=tags,
                    source=platform,
                    url=url,
                    published_at=published_at,
                    fetched_at=fetched_at,
                    text=card_text,
                    evidence_ids=evidence_ids,
                )
            )
        return records
