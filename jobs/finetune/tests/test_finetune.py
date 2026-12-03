"""Unit tests for Module M10t (Dataset Builder, LoRA Config, and Benchmark)."""

from __future__ import annotations

import csv
import json
from pathlib import Path

from jobs.finetune.benchmark import PredictionRecord, run_benchmark
from jobs.finetune.dataset_builder import (
    DIMENSIONS,
    build_hand_check_queue,
    build_seed_dataset,
    split_by_idea,
)
from jobs.finetune.train_lora import format_chat_messages, parse_args
from libs.schemas import DimensionScore


def test_dataset_builder_coverage_and_zero_idea_leakage() -> None:
    records = build_seed_dataset(num_ideas=60)
    assert len(records) == 360
    assert len(records) >= 300

    assert {r.dimension for r in records} == set(DIMENSIONS)
    for dim in DIMENSIONS:
        dim_scores = {int(r.target.score) for r in records if r.dimension == dim}
        assert dim_scores == {0, 1, 2, 3, 4, 5}

    verdict_tuning_ids = {"seed_idea_001", "seed_idea_002"}
    train_recs, val_recs = split_by_idea(
        records,
        train_ratio=0.8,
        seed=42,
        verdict_tuning_ids=verdict_tuning_ids,
    )
    train_ids = {r.idea_id for r in train_recs}
    val_ids = {r.idea_id for r in val_recs}

    assert len(train_ids) == 46
    assert len(val_ids) == 12
    assert train_ids.isdisjoint(val_ids)
    assert train_ids.isdisjoint(verdict_tuning_ids)
    assert val_ids.isdisjoint(verdict_tuning_ids)

    queue = build_hand_check_queue(records, total=60, seed=42)
    assert len(queue) == 60
    assert sum(1 for q in queue if q.reviewer == "member_1") == 30
    assert sum(1 for q in queue if q.reviewer == "member_2") == 30


def test_train_lora_helpers_without_cuda() -> None:
    sample = build_seed_dataset(num_ideas=50)[1]
    messages = format_chat_messages(sample.model_dump(mode="json"))
    assert [m["role"] for m in messages] == ["system", "user", "assistant"]
    parsed_target = DimensionScore.model_validate_json(messages[2]["content"])
    assert parsed_target.dimension == sample.dimension

    cfg = parse_args(["--rank", "16", "--lr", "2e-4", "--epochs", "3", "--batch-size", "4"])
    assert cfg.base_model == "Qwen/Qwen2.5-1.5B-Instruct"
    assert cfg.rank == 16
    assert cfg.epochs == 3


def test_benchmark_computes_metrics_and_writes_json_and_csv(tmp_path: Path) -> None:
    examples = build_seed_dataset(num_ideas=50)[:10]

    # Base: half valid JSON (off by 2.0), half invalid JSON, some fabricated IDs
    base_preds: list[PredictionRecord] = []
    finetuned_preds: list[PredictionRecord] = []
    hosted_preds: list[PredictionRecord] = []

    for idx, ex in enumerate(examples):
        real_ids = [ev.evidence_id for ev in ex.evidence]

        if idx % 2 == 0:
            delta = 2.0 if ex.target.score <= 3.0 else -2.0
            raw_base = ex.target.model_copy(
                update={
                    "score": max(0.0, min(5.0, ex.target.score + delta)),
                    "evidence_ids": real_ids if real_ids else ["ev_fake"],
                }
            ).model_dump_json()
        else:
            raw_base = "invalid-json"
        base_preds.append(
            PredictionRecord(
                idea_id=ex.idea_id,
                dimension=ex.dimension,
                raw_output=raw_base,
                latency_ms=420.0,
                cost_usd=0.0,
            )
        )

        # Fine-tuned: exact match, valid JSON, only real IDs
        raw_ft = ex.target.model_copy(
            update={"evidence_ids": real_ids}
        ).model_dump_json()
        finetuned_preds.append(
            PredictionRecord(
                idea_id=ex.idea_id,
                dimension=ex.dimension,
                raw_output=raw_ft,
                latency_ms=180.0,
                cost_usd=0.0,
            )
        )

        # Hosted: within 1.0 (off by 0.5), valid JSON, real IDs, non-zero cost
        hosted_val = ex.target.score - 0.5 if ex.target.score >= 0.5 else 0.5
        raw_hosted = ex.target.model_copy(
            update={
                "score": max(0.0, min(5.0, hosted_val)),
                "evidence_ids": real_ids,
            }
        ).model_dump_json()
        hosted_preds.append(
            PredictionRecord(
                idea_id=ex.idea_id,
                dimension=ex.dimension,
                raw_output=raw_hosted,
                latency_ms=650.0,
                cost_usd=0.0005,
            )
        )

    results = run_benchmark(
        examples=examples,
        model_predictions={
            "base": base_preds,
            "finetuned": finetuned_preds,
            "hosted": hosted_preds,
        },
        results_dir=tmp_path,
    )
    by_name = {r.model_name: r for r in results}

    assert by_name["base"].valid_json_pct == 50.0
    assert by_name["base"].mae > 1.0

    assert by_name["finetuned"].mae == 0.0
    assert by_name["finetuned"].within_1_pct == 100.0
    assert by_name["finetuned"].valid_json_pct == 100.0
    assert by_name["finetuned"].real_evidence_id_pct == 100.0
    assert by_name["finetuned"].cost_per_score_usd == 0.0

    assert by_name["hosted"].mae == 0.5
    assert by_name["hosted"].within_1_pct == 100.0
    assert by_name["hosted"].cost_per_score_usd == 0.0005

    json_file = tmp_path / "finetune_comparison.json"
    csv_file = tmp_path / "finetune_comparison.csv"
    assert json_file.is_file()
    assert csv_file.is_file()

    parsed_json = json.loads(json_file.read_text(encoding="utf-8"))
    assert len(parsed_json) == 3

    with csv_file.open("r", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert [row["model_name"] for row in rows] == ["base", "finetuned", "hosted"]
