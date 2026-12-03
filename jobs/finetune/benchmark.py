"""Benchmark Base vs. Fine-Tuned vs. Hosted scorers on the 60-example test set."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from pydantic import BaseModel, ValidationError

from jobs.finetune.dataset_builder import FinetuneExample
from libs.schemas import DimensionName, DimensionScore


class PredictionRecord(BaseModel):
    """Single model prediction captured for offline benchmarking."""

    idea_id: str
    dimension: DimensionName
    raw_output: str
    latency_ms: float = 0.0
    cost_usd: float = 0.0


class ModelBenchmarkMetrics(BaseModel):
    """Aggregated accuracy, reliability, latency, and cost metrics for one model."""

    model_name: str
    total_examples: int
    mae: float
    within_1_pct: float
    valid_json_pct: float
    real_evidence_id_pct: float
    avg_latency_ms: float
    cost_per_score_usd: float


def _parse_dimension_score(raw_output: str) -> DimensionScore | None:
    stripped = raw_output.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        stripped = "\n".join(lines).strip()
    try:
        return DimensionScore.model_validate_json(stripped)
    except (ValidationError, ValueError):
        return None


def evaluate_model(
    model_name: str,
    examples: list[FinetuneExample],
    predictions: list[PredictionRecord],
) -> ModelBenchmarkMetrics:
    """Compute MAE, within-1%, valid-JSON%, real-evidence-ID%, latency, and cost."""
    total = len(examples)
    if total == 0:
        return ModelBenchmarkMetrics(
            model_name=model_name,
            total_examples=0,
            mae=0.0,
            within_1_pct=0.0,
            valid_json_pct=0.0,
            real_evidence_id_pct=0.0,
            avg_latency_ms=0.0,
            cost_per_score_usd=0.0,
        )

    pred_by_key: dict[tuple[str, DimensionName], PredictionRecord] = {
        (p.idea_id, p.dimension): p for p in predictions
    }

    abs_errors: list[float] = []
    within_1_count = 0
    valid_json_count = 0
    real_ev_count = 0
    total_latency_ms = 0.0
    total_cost_usd = 0.0

    for ex in examples:
        pred_rec = pred_by_key.get((ex.idea_id, ex.dimension))
        if pred_rec is None:
            abs_errors.append(5.0)
            continue

        total_latency_ms += pred_rec.latency_ms
        total_cost_usd += pred_rec.cost_usd

        parsed = _parse_dimension_score(pred_rec.raw_output)
        if parsed is None:
            abs_errors.append(5.0)
            continue

        valid_json_count += 1
        err = abs(parsed.score - ex.target.score)
        abs_errors.append(err)
        if err <= 1.0:
            within_1_count += 1

        valid_ids = {ev.evidence_id for ev in ex.evidence}
        cited = set(parsed.evidence_ids)
        only_real_ids = cited.issubset(valid_ids)
        cites_when_available = len(cited) > 0 or len(valid_ids) == 0
        if only_real_ids and cites_when_available:
            real_ev_count += 1

    return ModelBenchmarkMetrics(
        model_name=model_name,
        total_examples=total,
        mae=round(sum(abs_errors) / total, 4),
        within_1_pct=round((within_1_count / total) * 100.0, 2),
        valid_json_pct=round((valid_json_count / total) * 100.0, 2),
        real_evidence_id_pct=round((real_ev_count / total) * 100.0, 2),
        avg_latency_ms=round(total_latency_ms / total, 2),
        cost_per_score_usd=round(total_cost_usd / total, 8),
    )


def run_benchmark(
    *,
    examples: list[FinetuneExample],
    model_predictions: dict[str, list[PredictionRecord]],
    results_dir: Path = Path("eval/results"),
) -> list[ModelBenchmarkMetrics]:
    """Evaluate models and write finetune_comparison.json and finetune_comparison.csv."""
    results = [
        evaluate_model(model_name, examples, preds)
        for model_name, preds in model_predictions.items()
    ]

    results_dir.mkdir(parents=True, exist_ok=True)
    json_path = results_dir / "finetune_comparison.json"
    csv_path = results_dir / "finetune_comparison.csv"

    json_path.write_text(
        json.dumps([r.model_dump(mode="json") for r in results], indent=2),
        encoding="utf-8",
    )

    fieldnames = [
        "model_name",
        "total_examples",
        "mae",
        "within_1_pct",
        "valid_json_pct",
        "real_evidence_id_pct",
        "avg_latency_ms",
        "cost_per_score_usd",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for r in results:
            writer.writerow(r.model_dump(mode="json"))

    return results


def _load_examples(path: Path) -> list[FinetuneExample]:
    examples: list[FinetuneExample] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            stripped = line.strip()
            if not stripped:
                continue
            raw = json.loads(stripped)
            if "example" in raw:
                examples.append(FinetuneExample.model_validate(raw["example"]))
            else:
                examples.append(FinetuneExample.model_validate(raw))
    return examples


def _load_predictions(path: Path) -> list[PredictionRecord]:
    preds: list[PredictionRecord] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            stripped = line.strip()
            if stripped:
                preds.append(PredictionRecord.model_validate_json(stripped))
    return preds


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark Base vs Fine-Tuned vs Hosted.")
    parser.add_argument(
        "--test-file",
        type=Path,
        default=Path("eval/finetune_data/hand_check_queue.jsonl"),
    )
    parser.add_argument("--base-preds", type=Path, required=True)
    parser.add_argument("--finetuned-preds", type=Path, required=True)
    parser.add_argument("--hosted-preds", type=Path, required=True)
    parser.add_argument("--results-dir", type=Path, default=Path("eval/results"))
    args = parser.parse_args(argv)

    examples = _load_examples(args.test_file)
    model_predictions = {
        "base": _load_predictions(args.base_preds),
        "finetuned": _load_predictions(args.finetuned_preds),
        "hosted": _load_predictions(args.hosted_preds),
    }
    run_benchmark(
        examples=examples,
        model_predictions=model_predictions,
        results_dir=args.results_dir,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
