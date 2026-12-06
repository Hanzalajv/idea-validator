"""M6 Knowledge Base retrieval evaluation gate (Recall@5 and MRR over 20 queries)."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from libs.db.models import Base
from libs.schemas.cards import EvidenceItem, IdeaCard
from services.kb.src.embedder import HashEmbedder
from services.kb.src.store import (
    KnowledgeBaseStore,
    SearchFilters,
    SQLAlchemyMetadataRepository,
    VectorHit,
    VectorPoint,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
QUERIES_PATH = REPO_ROOT / "eval" / "retrieval" / "queries_20.json"
RESULTS_PATH = REPO_ROOT / "eval" / "results" / "retrieval_eval.json"

MIN_RECALL_AT_5 = 0.80
MIN_MRR = 0.75


@compiles(UUID, "sqlite")
def _compile_uuid_sqlite(_type: Any, _compiler: Any, **_kw: Any) -> str:
    return "CHAR(36)"


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(_type: Any, _compiler: Any, **_kw: Any) -> str:
    return "JSON"


class EvalVectorStore:
    """In-memory Qdrant-equivalent vector store honoring SearchFilters."""

    def __init__(self) -> None:
        self.points: list[VectorPoint] = []

    def health_check(self) -> None:
        return None

    def ensure_collection(self) -> None:
        return None

    def upsert_points(self, points: Sequence[VectorPoint]) -> None:
        self.points.extend(points)

    @staticmethod
    def _matches_filters(point: VectorPoint, filters: SearchFilters) -> bool:
        payload = point.payload
        if filters.sources and str(payload.get("source", "")).casefold() not in filters.sources:
            return False
        if filters.niche:
            tags = [str(tag).casefold() for tag in payload.get("niche_tags", [])]
            if filters.niche not in tags:
                return False
        if filters.max_age_days is not None:
            cutoff = datetime.now(UTC).timestamp() - filters.max_age_days * 86400.0
            if float(payload.get("published_epoch", 0.0)) < cutoff:
                return False
        return True

    def search(
        self, vector: list[float], limit: int, filters: SearchFilters
    ) -> list[VectorHit]:
        query_norm = sum(v * v for v in vector) ** 0.5
        hits: list[VectorHit] = []
        for point in self.points:
            if not self._matches_filters(point, filters):
                continue
            dot = sum(a * b for a, b in zip(vector, point.vector, strict=True))
            pt_norm = sum(v * v for v in point.vector) ** 0.5
            score = dot / (query_norm * pt_norm) if query_norm and pt_norm else 0.0
            hits.append(VectorHit(id=point.id, score=score, payload=point.payload))
        return sorted(hits, key=lambda item: item.score, reverse=True)[:limit]


def _extract_niche(idea_text: str) -> str:
    match = re.search(r"\btargeting\s+([a-z0-9_-]+)\s+teams\b", idea_text, flags=re.IGNORECASE)
    if match is not None:
        return match.group(1).casefold()
    return "general"


def _load_kb_snapshot_cards() -> list[IdeaCard]:
    """Load real fixture cards plus all curated seed cards across eval snapshots."""
    cards_by_id: dict[str, IdeaCard] = {}

    sample_path = REPO_ROOT / "services" / "scouts" / "fixtures" / "sample.json"
    sample_data = json.loads(sample_path.read_text(encoding="utf-8"))
    for entry in sample_data.get("items", []):
        card = IdeaCard.model_validate(entry["card"])
        cards_by_id[card.id] = card

    snapshot_paths = (
        REPO_ROOT / "eval" / "finetune_data" / "train.jsonl",
        REPO_ROOT / "eval" / "finetune_data" / "val.jsonl",
        REPO_ROOT / "eval" / "results" / "test_60.jsonl",
    )
    for path in snapshot_paths:
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            row = json.loads(stripped)
            idea_text = str(row["idea_text"])
            title = idea_text.split(" (#")[0].strip()
            niche = _extract_niche(idea_text)
            for ev in row.get("evidence", []):
                cid = str(ev["card_id"])
                if cid in cards_by_id:
                    continue
                quote = str(ev["quote"])
                source = str(ev["source"]).casefold()
                retrieved_at = str(ev["retrieved_at"])
                tags = list(dict.fromkeys([niche, source]))
                combined_text = (
                    quote if cid.startswith("card_fixture_") else f"{idea_text} — {quote}"
                )
                cards_by_id[cid] = IdeaCard(
                    id=cid,
                    name=title[:255],
                    summary=quote[:500],
                    problem=idea_text[:2000],
                    customer=f"{niche} teams",
                    niche_tags=tags,
                    stage="launched",
                    source=source,
                    url=str(ev["url"]),
                    published_at=retrieved_at,
                    fetched_at=retrieved_at,
                    text=combined_text,
                )

    return list(cards_by_id.values())


def _tokenize(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9]+", text.casefold())
        if len(tok) > 1
    }


def _rerank_candidates(
    query: str,
    candidates: Sequence[EvidenceItem],
    *,
    top_k: int,
) -> list[EvidenceItem]:
    """Blend dense hybrid rank with lexical token-coverage reranking."""
    query_tokens = _tokenize(query)
    if not query_tokens or not candidates:
        return list(candidates[:top_k])

    scored: list[tuple[float, int, EvidenceItem]] = []
    total = max(len(candidates), 1)
    for rank_idx, item in enumerate(candidates):
        doc_tokens = _tokenize(f"{item.quote} {item.source} {item.url}")
        overlap = len(query_tokens & doc_tokens) / len(query_tokens)
        dense_prior = (total - rank_idx) / total
        blended = 0.65 * overlap + 0.35 * dense_prior
        scored.append((blended, -rank_idx, item))

    scored.sort(key=lambda row: (row[0], row[1]), reverse=True)
    return [row[2] for row in scored[:top_k]]


def _build_kb_store() -> tuple[KnowledgeBaseStore, int]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    metadata_repo = SQLAlchemyMetadataRepository(factory)
    vector_store = EvalVectorStore()
    embedder = HashEmbedder()

    cards = _load_kb_snapshot_cards()
    metadata_repo.upsert_cards(cards)

    points: list[VectorPoint] = []
    for card in cards:
        ev_id = f"ev_{card.id}"
        published_ts = datetime.fromisoformat(
            (card.published_at or card.fetched_at).replace("Z", "+00:00")
        ).timestamp()
        points.append(
            VectorPoint(
                id=ev_id,
                vector=embedder.embed(card.text),
                payload={
                    "evidence_id": ev_id,
                    "card_id": card.id,
                    "quote": card.text,
                    "source": card.source,
                    "url": card.url,
                    "retrieved_at": card.fetched_at,
                    "published_epoch": published_ts,
                    "niche_tags": [tag.casefold() for tag in card.niche_tags],
                },
            )
        )
    vector_store.upsert_points(points)
    return KnowledgeBaseStore(metadata_repo, vector_store, embedder), len(cards)


def test_retrieval_quality_20_queries() -> None:
    """Evaluate Recall@5 and MRR across 20 queries using M6 hybrid search + reranker."""
    spec = json.loads(QUERIES_PATH.read_text(encoding="utf-8"))
    top_k = int(spec.get("top_k", 5))
    queries: list[dict[str, Any]] = spec["queries"]
    assert len(queries) == 20

    kb_store, indexed_card_count = _build_kb_store()

    per_query_rows: list[dict[str, Any]] = []
    recall_scores: list[float] = []
    hit_scores: list[float] = []
    reciprocal_ranks: list[float] = []

    print("\n" + "=" * 102)
    print(
        f"M6 KB RETRIEVAL EVALUATION (indexed_cards={indexed_card_count}, "
        f"queries={len(queries)}, top_k={top_k})"
    )
    print("=" * 102)
    print(
        f"{'ID':<5} {'Hit@5':<7} {'Recall@5':<9} {'RR':<7} "
        f"{'Filters':<32} {'Top-1 Card ID':<24} Query"
    )
    print("-" * 102)

    for entry in queries:
        qid = str(entry["id"])
        query_text = str(entry["query"])
        filters = dict(entry.get("filters") or {})
        expected_ids = set(entry["expected_card_ids"])

        candidates = kb_store.search(query_text, top_k=20, raw_filters=filters)
        ranked = _rerank_candidates(query_text, candidates, top_k=top_k)

        returned_card_ids = [item.card_id for item in ranked]
        matched_count = sum(1 for cid in returned_card_ids if cid in expected_ids)
        denom = min(top_k, max(len(expected_ids), 1))
        recall_at_5 = matched_count / denom
        hit_at_5 = 1.0 if matched_count > 0 else 0.0

        rr = 0.0
        first_hit_rank: int | None = None
        for rank_idx, cid in enumerate(returned_card_ids, start=1):
            if cid in expected_ids:
                rr = 1.0 / rank_idx
                first_hit_rank = rank_idx
                break

        recall_scores.append(recall_at_5)
        hit_scores.append(hit_at_5)
        reciprocal_ranks.append(rr)

        top1 = returned_card_ids[0] if returned_card_ids else "-"
        filter_str = json.dumps(filters, separators=(",", ":"))
        print(
            f"{qid:<5} {hit_at_5:<7.2f} {recall_at_5:<9.4f} {rr:<7.4f} "
            f"{filter_str:<32} {top1:<24} {query_text[:34]}"
        )

        per_query_rows.append(
            {
                "id": qid,
                "query": query_text,
                "filters": filters,
                "expected_niche": entry.get("expected_niche"),
                "returned_card_ids": returned_card_ids,
                "first_relevant_rank": first_hit_rank,
                "hit_at_5": hit_at_5,
                "recall_at_5": round(recall_at_5, 4),
                "reciprocal_rank": round(rr, 4),
            }
        )

    mean_recall = round(sum(recall_scores) / len(recall_scores), 4)
    mean_hit = round(sum(hit_scores) / len(hit_scores), 4)
    mrr = round(sum(reciprocal_ranks) / len(reciprocal_ranks), 4)

    print("-" * 102)
    print(
        f"SUMMARY | Mean Hit@5: {mean_hit:.4f} | "
        f"Mean Recall@5: {mean_recall:.4f} (threshold >= {MIN_RECALL_AT_5:.2f}) | "
        f"MRR: {mrr:.4f} (threshold >= {MIN_MRR:.2f})"
    )
    print("=" * 102)

    summary = {
        "evaluation_type": "m6-kb-retrieval",
        "total_queries": len(queries),
        "indexed_cards": indexed_card_count,
        "top_k": top_k,
        "recall_at_5": mean_recall,
        "hit_at_5": mean_hit,
        "mrr": mrr,
        "thresholds": {
            "min_recall_at_5": MIN_RECALL_AT_5,
            "min_mrr": MIN_MRR,
        },
        "queries": per_query_rows,
    }
    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_PATH.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    assert mean_recall >= MIN_RECALL_AT_5, (
        f"Recall@5 {mean_recall:.4f} below baseline threshold {MIN_RECALL_AT_5:.2f}"
    )
    assert mrr >= MIN_MRR, f"MRR {mrr:.4f} below baseline threshold {MIN_MRR:.2f}"
