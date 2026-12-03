"""Fine-tuning dataset builder with strict idea_id-level 80/20 splitting."""

from __future__ import annotations

import argparse
import os
import random
from pathlib import Path

import httpx
from dotenv import load_dotenv
from pydantic import BaseModel

from libs.schemas import DimensionName, DimensionScore, EvidenceItem

load_dotenv(override=False)

DIMENSIONS: tuple[DimensionName, ...] = (
    "demand_pain",
    "competition",
    "differentiation",
    "feasibility",
    "risk",
    "learning",
)

_IDEA_TOPICS: tuple[tuple[str, str], ...] = (
    ("CI Flake Root-Cause Clusterer", "devtools"),
    ("Local-First RAG Regression Harness", "ai-evals"),
    ("SQLite Schema Migration Diff Viewer", "databases"),
    ("Automated SOC2 Evidence Collector", "security"),
    ("HIPAA Clinic Prescription Scraper", "healthcare"),
    ("Python Monorepo Dead-Code Pruner", "devtools"),
    ("Kubernetes Cost Anomaly Slack Bot", "infra"),
    ("Offline Voice Note Flashcard Maker", "edtech"),
    ("Generic URL Shortener SaaS", "commodity"),
    ("API Contract Drift Detector for FastAPI", "devtools"),
)


class FinetuneExample(BaseModel):
    """Single supervised fine-tuning record for rubric scoring."""

    idea_id: str
    idea_text: str
    dimension: DimensionName
    features: dict[str, float | int | str]
    evidence: list[EvidenceItem]
    target: DimensionScore


class HandCheckItem(BaseModel):
    """Balanced human-verification record exported to hand_check_queue.jsonl."""

    reviewer: str
    example: FinetuneExample
    human_score: int | None = None
    notes: str = ""


def _features_for_score(dimension: DimensionName, score: int) -> dict[str, float | int | str]:
    ratio = round(score / 5.0, 2)
    if dimension == "demand_pain":
        return {
            "n_sources": max(0, score * 2),
            "n_platforms": min(3, max(0, (score + 1) // 2)),
            "complaint_count": score * 4,
            "trend_growth": round(ratio * 0.6, 2),
        }
    if dimension == "competition":
        return {
            "competitor_count": max(0, (5 - score) * 5),
            "oss_alternatives": max(0, 5 - score),
            "funded_incumbents": max(0, (5 - score) // 2),
            "market_saturation": round(1.0 - ratio * 0.85, 2),
        }
    if dimension == "differentiation":
        return {
            "gap_match_score": ratio,
            "unique_wedge_count": score,
            "niche_overlap_ratio": round(1.0 - ratio * 0.8, 2),
            "switching_barrier": round(ratio * 0.9, 2),
        }
    if dimension == "feasibility":
        return {
            "estimated_weeks": max(2, 12 - score * 2),
            "available_hours_total": 120 + score * 30,
            "skill_coverage_ratio": ratio,
            "compute_fit": round(max(0.1, ratio), 2),
        }
    if dimension == "risk":
        return {
            "pii_sensitivity": round(1.0 - ratio, 2),
            "regulatory_exposure": round(1.0 - ratio, 2),
            "hallucination_impact": round(max(0.0, 0.9 - ratio * 0.8), 2),
            "dependency_fragility": round(max(0.0, 0.8 - ratio * 0.7), 2),
        }
    return {
        "new_skill_count": max(0, score - 1),
        "portfolio_signal_score": ratio,
        "architecture_depth": ratio,
        "stretch_ratio": round(ratio * 0.85, 2),
    }


def _make_evidence_for_example(
    idea_id: str,
    dimension: DimensionName,
    topic: str,
    score: int,
) -> list[EvidenceItem]:
    if score == 0 and dimension == "demand_pain":
        return []
    ev_id_1 = f"ev_{idea_id}_{dimension}_hn"
    ev_id_2 = f"ev_{idea_id}_{dimension}_gh"
    items = [
        EvidenceItem(
            evidence_id=ev_id_1,
            card_id=f"card_{idea_id}_1",
            quote=f"HN signal for {topic} ({dimension}={score}): users report recurring pain.",
            source="hackernews",
            url=f"https://news.ycombinator.com/item?id={abs(hash(ev_id_1)) % 900000 + 100000}",
            retrieved_at="2026-12-04T00:00:00Z",
        )
    ]
    if score >= 3:
        items.append(
            EvidenceItem(
                evidence_id=ev_id_2,
                card_id=f"card_{idea_id}_2",
                quote=f"GitHub issue trend on {topic} highlights gap for {dimension}={score}.",
                source="github",
                url=f"https://github.com/example/{idea_id}-{dimension}",
                retrieved_at="2026-12-04T00:00:01Z",
            )
        )
    return items


def build_seed_dataset(num_ideas: int = 60) -> list[FinetuneExample]:
    """Build >=300 deterministic training records across all 6 dimensions and scores 0..5."""
    if num_ideas < 50:
        raise ValueError("num_ideas must be >= 50 to produce >= 300 records.")

    records: list[FinetuneExample] = []
    for idx in range(num_ideas):
        idea_id = f"seed_idea_{idx + 1:03d}"
        topic, domain = _IDEA_TOPICS[idx % len(_IDEA_TOPICS)]
        idea_text = (
            f"{topic} (#{idx + 1}) targeting {domain} teams with Python/FastAPI backend "
            f"and automated workflow integration."
        )
        for dim_offset, dimension in enumerate(DIMENSIONS):
            score_val = (idx + dim_offset) % 6
            features = _features_for_score(dimension, score_val)
            evidence = _make_evidence_for_example(idea_id, dimension, topic, score_val)
            cited_ids = [ev.evidence_id for ev in evidence]
            target = DimensionScore(
                dimension=dimension,
                score=float(score_val),
                confidence=0.0 if not cited_ids else round(0.65 + 0.05 * score_val, 2),
                evidence_ids=cited_ids,
                features=features,
                reason=(
                    "Abstained: no supporting evidence"
                    if not cited_ids
                    else f"Rubric anchor {score_val} matched for {dimension} on {topic}."
                ),
                rubric_version=f"{dimension}@v1",
                model="seed-curator-v1",
            )
            records.append(
                FinetuneExample(
                    idea_id=idea_id,
                    idea_text=idea_text,
                    dimension=dimension,
                    features=features,
                    evidence=evidence,
                    target=target,
                )
            )
    return records


def build_dataset_from_kb(kb_url: str, *, min_ideas: int = 60) -> list[FinetuneExample]:
    """Fetch evidence cards from KB_URL/search and synthesize labeled training records."""
    if not kb_url:
        raise RuntimeError("KB_URL must be configured when using --source kb.")

    resp = httpx.post(
        f"{kb_url.rstrip('/')}/search",
        json={"query": "software developer workflow", "filters": {}, "top_k": 50},
        timeout=15.0,
    )
    resp.raise_for_status()
    items = [EvidenceItem.model_validate(raw) for raw in resp.json().get("items", [])]
    if not items:
        return build_seed_dataset(num_ideas=min_ideas)

    base_records = build_seed_dataset(num_ideas=min_ideas)
    hydrated: list[FinetuneExample] = []
    for idx, rec in enumerate(base_records):
        kb_item = items[idx % len(items)]
        merged_ev = list(rec.evidence)
        if rec.target.score > 0:
            merged_ev.append(kb_item)
        cited = [ev.evidence_id for ev in merged_ev]
        updated_target = rec.target.model_copy(update={"evidence_ids": cited})
        hydrated.append(
            rec.model_copy(update={"evidence": merged_ev, "target": updated_target})
        )
    return hydrated


def split_by_idea(
    records: list[FinetuneExample],
    *,
    train_ratio: float = 0.8,
    seed: int = 42,
    verdict_tuning_ids: set[str] | None = None,
) -> tuple[list[FinetuneExample], list[FinetuneExample]]:
    """Split records 80/20 strictly by idea_id with zero overlap assertion."""
    excluded = verdict_tuning_ids or set()
    filtered = [rec for rec in records if rec.idea_id not in excluded]
    idea_ids = sorted({rec.idea_id for rec in filtered})

    rng = random.Random(seed)
    rng.shuffle(idea_ids)

    split_idx = int(len(idea_ids) * train_ratio)
    train_ids = set(idea_ids[:split_idx])
    val_ids = set(idea_ids[split_idx:])

    assert train_ids.isdisjoint(val_ids), "Train/val idea_id overlap detected!"
    assert train_ids.isdisjoint(excluded), "Train/verdict_tuning idea_id overlap detected!"
    assert val_ids.isdisjoint(excluded), "Val/verdict_tuning idea_id overlap detected!"

    train_records = [rec for rec in filtered if rec.idea_id in train_ids]
    val_records = [rec for rec in filtered if rec.idea_id in val_ids]
    return train_records, val_records


def build_hand_check_queue(
    records: list[FinetuneExample],
    *,
    total: int = 60,
    seed: int = 42,
) -> list[HandCheckItem]:
    """Export 60 balanced examples (30 member_1, 30 member_2) for human label review."""
    per_dim = total // len(DIMENSIONS)
    rng = random.Random(seed)
    selected: list[FinetuneExample] = []

    for dim in DIMENSIONS:
        dim_records = [r for r in records if r.dimension == dim]
        by_score: dict[int, list[FinetuneExample]] = {s: [] for s in range(6)}
        for rec in dim_records:
            by_score[int(round(rec.target.score))].append(rec)

        dim_picked: list[FinetuneExample] = []
        score_cycle = 0
        while len(dim_picked) < per_dim and any(by_score.values()):
            bucket = by_score[score_cycle % 6]
            if bucket:
                idx = rng.randrange(len(bucket))
                dim_picked.append(bucket.pop(idx))
            score_cycle += 1
        selected.extend(dim_picked)

    rng.shuffle(selected)
    half = len(selected) // 2
    queue: list[HandCheckItem] = []
    for idx, example in enumerate(selected[:total]):
        reviewer = "member_1" if idx < half else "member_2"
        queue.append(HandCheckItem(reviewer=reviewer, example=example))
    return queue


def write_jsonl(path: Path, items: list[BaseModel]) -> None:
    """Write Pydantic models to a UTF-8 JSONL file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for item in items:
            fh.write(f"{item.model_dump_json()}\n")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build M10t fine-tuning dataset splits.")
    parser.add_argument("--source", choices=["seed", "kb"], default="seed")
    parser.add_argument("--output-dir", type=Path, default=Path("eval/finetune_data"))
    parser.add_argument("--kb-url", default=os.getenv("KB_URL", ""))
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    records = (
        build_dataset_from_kb(args.kb_url)
        if args.source == "kb"
        else build_seed_dataset()
    )
    train_recs, val_recs = split_by_idea(records, train_ratio=0.8, seed=args.seed)
    hand_check = build_hand_check_queue(val_recs if len(val_recs) >= 60 else records)

    write_jsonl(args.output_dir / "train.jsonl", list(train_recs))
    write_jsonl(args.output_dir / "val.jsonl", list(val_recs))
    write_jsonl(args.output_dir / "hand_check_queue.jsonl", list(hand_check))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
