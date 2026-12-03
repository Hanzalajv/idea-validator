"""Data freshness, niche coverage, and verdict distribution drift reporter."""

from __future__ import annotations

import argparse
from datetime import UTC, datetime, timedelta
from pathlib import Path
from statistics import median

from pydantic import BaseModel
from sqlalchemy import select

from libs.db.models import Card, CardSource, Niche, VerdictRecord
from libs.db.session import SessionLocal

VERDICT_LABELS: tuple[str, ...] = (
    "GO",
    "PIVOT",
    "NO-GO",
    "INSUFFICIENT_EVIDENCE",
)


class FreshnessMetrics(BaseModel):
    """Card age metrics in days."""

    card_count: int
    median_age_days: float
    max_age_days: float
    stale_flagged: bool


class NicheCoverageMetrics(BaseModel):
    """Active niche count and multi-source coverage percentage."""

    active_niches_count: int
    total_queries_or_niches: int
    pct_queries_with_3plus_sources: float


class VerdictShiftMetrics(BaseModel):
    """Verdict distribution shift between historical baseline and recent window."""

    historical_distribution: dict[str, float]
    recent_distribution: dict[str, float]
    l1_shift: float
    tvd_shift: float
    drift_flagged: bool


class DriftReport(BaseModel):
    """Structured Drift Report output."""

    generated_at: str
    freshness: FreshnessMetrics
    niche_coverage: NicheCoverageMetrics
    verdict_shift: VerdictShiftMetrics


def compute_freshness(
    card_dates: list[datetime],
    *,
    now: datetime | None = None,
    stale_days: float = 30.0,
) -> FreshnessMetrics:
    """Compute median and max age in days across cards."""
    if not card_dates:
        return FreshnessMetrics(
            card_count=0,
            median_age_days=0.0,
            max_age_days=0.0,
            stale_flagged=True,
        )
    ref_now = now or datetime.now(UTC)
    ages = [
        max(0.0, (ref_now - dt.astimezone(UTC)).total_seconds() / 86400.0)
        for dt in card_dates
    ]
    med_age = round(float(median(ages)), 2)
    max_age = round(max(ages), 2)
    stale = med_age > stale_days or max_age > stale_days
    return FreshnessMetrics(
        card_count=len(ages),
        median_age_days=med_age,
        max_age_days=max_age,
        stale_flagged=stale,
    )


def compute_niche_coverage(
    niche_statuses: list[str],
    source_counts_per_query: list[int],
) -> NicheCoverageMetrics:
    """Compute active niche count and % of queries with >= 3 supporting sources."""
    active_count = sum(1 for status in niche_statuses if status.lower() == "active")
    total_q = len(source_counts_per_query)
    covered = sum(1 for count in source_counts_per_query if count >= 3)
    pct = round((covered / total_q) * 100.0, 2) if total_q > 0 else 0.0
    return NicheCoverageMetrics(
        active_niches_count=active_count,
        total_queries_or_niches=total_q,
        pct_queries_with_3plus_sources=pct,
    )


def _normalize_distribution(labels: list[str]) -> dict[str, float]:
    total = len(labels)
    if total == 0:
        return {lbl: 0.0 for lbl in VERDICT_LABELS}
    counts = {lbl: 0 for lbl in VERDICT_LABELS}
    for lbl in labels:
        if lbl in counts:
            counts[lbl] += 1
    return {lbl: round(counts[lbl] / total, 6) for lbl in VERDICT_LABELS}


def compute_verdict_shift(
    historical_labels: list[str],
    recent_labels: list[str],
    *,
    shift_threshold: float = 0.15,
) -> VerdictShiftMetrics:
    """Compute L1 and TVD distribution shift and flag drift if L1 > threshold."""
    hist_dist = _normalize_distribution(historical_labels)
    recent_dist = _normalize_distribution(recent_labels)
    l1 = round(
        sum(abs(recent_dist[lbl] - hist_dist[lbl]) for lbl in VERDICT_LABELS), 6
    )
    tvd = round(0.5 * l1, 6)
    return VerdictShiftMetrics(
        historical_distribution=hist_dist,
        recent_distribution=recent_dist,
        l1_shift=l1,
        tvd_shift=tvd,
        drift_flagged=l1 > shift_threshold,
    )


def build_drift_report(
    *,
    card_dates: list[datetime],
    niche_statuses: list[str],
    source_counts_per_query: list[int],
    historical_verdicts: list[str],
    recent_verdicts: list[str],
    now: datetime | None = None,
    stale_days: float = 30.0,
    shift_threshold: float = 0.15,
) -> DriftReport:
    """Assemble full DriftReport from observed datasets."""
    return DriftReport(
        generated_at=(now or datetime.now(UTC)).isoformat(),
        freshness=compute_freshness(
            card_dates, now=now, stale_days=stale_days
        ),
        niche_coverage=compute_niche_coverage(
            niche_statuses, source_counts_per_query
        ),
        verdict_shift=compute_verdict_shift(
            historical_verdicts, recent_verdicts, shift_threshold=shift_threshold
        ),
    )


def _sample_report(
    *, stale_days: float = 30.0, shift_threshold: float = 0.15
) -> DriftReport:
    now = datetime.now(UTC)
    card_dates = [now - timedelta(days=d) for d in (2, 5, 8, 12, 18)]
    niche_statuses = ["active", "active", "active", "crowded"]
    source_counts = [4, 5, 3, 2, 4]
    hist_verdicts = ["GO", "GO", "PIVOT", "PIVOT", "NO-GO", "INSUFFICIENT_EVIDENCE"]
    recent_verdicts = ["GO", "GO", "PIVOT", "PIVOT", "NO-GO", "INSUFFICIENT_EVIDENCE"]
    return build_drift_report(
        card_dates=card_dates,
        niche_statuses=niche_statuses,
        source_counts_per_query=source_counts,
        historical_verdicts=hist_verdicts,
        recent_verdicts=recent_verdicts,
        now=now,
        stale_days=stale_days,
        shift_threshold=shift_threshold,
    )


def _load_from_db(
    *, stale_days: float = 30.0, shift_threshold: float = 0.15
) -> DriftReport:
    with SessionLocal() as db:
        card_dates = list(db.scalars(select(Card.created_at)).all())
        niche_rows = list(db.scalars(select(Niche)).all())
        niche_statuses = [n.status for n in niche_rows]
        source_counts: list[int] = []
        for niche in niche_rows:
            cards_in_niche = list(
                db.scalars(select(Card.id).where(Card.niche == niche.name)).all()
            )
            if not cards_in_niche:
                source_counts.append(0)
                continue
            src_count = len(
                list(
                    db.scalars(
                        select(CardSource.id).where(
                            CardSource.card_id.in_(cards_in_niche)
                        )
                    ).all()
                )
            )
            source_counts.append(src_count)

        verdict_rows = list(
            db.scalars(
                select(VerdictRecord).order_by(VerdictRecord.created_at.asc())
            ).all()
        )
        labels = [v.verdict for v in verdict_rows]
        mid = len(labels) // 2
        historical = labels[:mid] if mid > 0 else labels
        recent = labels[mid:] if mid > 0 else labels

    return build_drift_report(
        card_dates=card_dates,
        niche_statuses=niche_statuses,
        source_counts_per_query=source_counts,
        historical_verdicts=historical,
        recent_verdicts=recent,
        stale_days=stale_days,
        shift_threshold=shift_threshold,
    )


def render_markdown_summary(report: DriftReport) -> str:
    """Render a concise Markdown summary of the DriftReport."""
    lines = [
        "# Idea Validator Drift Report",
        f"Generated: {report.generated_at}",
        "",
        "## Data Freshness",
        f"- Card count: {report.freshness.card_count}",
        f"- Median age (days): {report.freshness.median_age_days}",
        f"- Max age (days): {report.freshness.max_age_days}",
        f"- Stale (>30d): {report.freshness.stale_flagged}",
        "",
        "## Niche Coverage",
        f"- Active niches: {report.niche_coverage.active_niches_count}",
        f"- Queries >= 3 sources: {report.niche_coverage.pct_queries_with_3plus_sources}%",
        "",
        "## Verdict Distribution Shift",
        f"- L1 shift: {report.verdict_shift.l1_shift}",
        f"- TVD shift: {report.verdict_shift.tvd_shift}",
        f"- Drift flagged (>0.15): {report.verdict_shift.drift_flagged}",
    ]
    return "\n".join(lines) + "\n"


def write_drift_report(
    report: DriftReport,
    *,
    output_path: Path,
    md_output_path: Path | None = None,
) -> None:
    """Persist JSON and Markdown drift reports."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    md_path = md_output_path or output_path.with_suffix(".md")
    md_path.write_text(render_markdown_summary(report), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate AgenticOps drift report.")
    parser.add_argument(
        "--output", type=Path, default=Path("eval/results/drift_report.json")
    )
    parser.add_argument("--md-output", type=Path, default=None)
    parser.add_argument("--source", choices=["db", "sample"], default="sample")
    parser.add_argument("--stale-days", type=float, default=30.0)
    parser.add_argument("--shift-threshold", type=float, default=0.15)
    args = parser.parse_args(argv)

    report = (
        _load_from_db(
            stale_days=args.stale_days, shift_threshold=args.shift_threshold
        )
        if args.source == "db"
        else _sample_report(
            stale_days=args.stale_days, shift_threshold=args.shift_threshold
        )
    )
    write_drift_report(
        report, output_path=args.output, md_output_path=args.md_output
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
