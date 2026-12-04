"""Deterministic topic clustering, gap extraction, and trend ranking."""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from itertools import combinations
from typing import Literal

from services.analyst.src.models import AnalystRecord, NicheResult
from services.kb.src.embedder import HashEmbedder

TrendLabel = Literal["breakout", "rising", "steady", "declining"]

_PLATFORM_TAGS = {"reddit", "hackernews", "github", "synthetic-fixture"}
_STOP_WORDS = {
    "about",
    "after",
    "also",
    "because",
    "being",
    "builder",
    "builders",
    "could",
    "derived",
    "discuss",
    "each",
    "from",
    "have",
    "into",
    "looking",
    "maintainer",
    "maintainers",
    "more",
    "need",
    "needs",
    "other",
    "over",
    "practical",
    "recurring",
    "reports",
    "signal",
    "small",
    "software",
    "some",
    "such",
    "synthetic",
    "team",
    "teams",
    "that",
    "their",
    "there",
    "these",
    "this",
    "those",
    "through",
    "under",
    "unmet",
    "variation",
    "variations",
    "very",
    "want",
    "way",
    "with",
    "workflow",
    "workflows",
    "would",
}
_PAIN_CUES = (
    "pain",
    "frustrat",
    "manual",
    "flaky",
    "fail",
    "broken",
    "struggle",
    "cost",
    "time",
    "hours",
    "slow",
    "error",
    "unreliable",
    "repetitive",
    "difficult",
    "waste",
    "issue",
    "problem",
    "complaint",
)


def _tokens(text: str) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-z][a-z0-9-]{2,}", text.casefold())
        if token not in _STOP_WORDS and token not in _PLATFORM_TAGS
    }


def _record_text(record: AnalystRecord) -> str:
    return " ".join(
        part
        for part in (
            record.name,
            record.summary,
            record.problem,
            record.customer,
            record.text,
            " ".join(record.niche_tags),
        )
        if part
    )


def _normalized_tags(record: AnalystRecord) -> set[str]:
    return {
        tag.casefold().strip().replace("_", "-")
        for tag in record.niche_tags
        if tag.strip()
        and tag.casefold().strip().replace("_", "-") not in _PLATFORM_TAGS
    }


def _topic_key(
    record: AnalystRecord,
    tag_frequency: Counter[str],
    token_frequency: Counter[str],
) -> str:
    tags = _normalized_tags(record)
    if tags:
        return min(tags, key=lambda tag: (tag_frequency[tag], tag))
    terms = _tokens(" ".join((record.name, record.problem, record.summary)))
    if terms:
        return min(terms, key=lambda term: (token_frequency[term], term))
    return "general"


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    return sum(a * b for a, b in zip(left, right, strict=True))


def _group_records(
    records: Sequence[AnalystRecord],
) -> list[tuple[str, list[AnalystRecord]]]:
    tag_frequency: Counter[str] = Counter()
    token_frequency: Counter[str] = Counter()
    for record in records:
        tag_frequency.update(_normalized_tags(record))
        token_frequency.update(_tokens(_record_text(record)))

    initial: dict[str, list[AnalystRecord]] = defaultdict(list)
    for record in records:
        initial[_topic_key(record, tag_frequency, token_frequency)].append(record)

    group_keys = sorted(initial)
    if len(group_keys) < 2:
        return [(key, initial[key]) for key in group_keys]

    signatures = {
        key: set().union(*(_tokens(_record_text(record)) for record in initial[key]))
        for key in group_keys
    }
    centroids: dict[str, list[float]] = {}
    embedder = HashEmbedder()
    for key in group_keys:
        vectors = [embedder.embed(_record_text(record)) for record in initial[key]]
        centroid = [
            sum(vector[index] for vector in vectors) / len(vectors)
            for index in range(embedder.dimension)
        ]
        norm = math.sqrt(sum(value * value for value in centroid))
        centroids[key] = (
            [value / norm for value in centroid] if norm else centroid
        )

    candidates: Iterable[tuple[str, str]]
    if len(group_keys) <= 128:
        candidates = combinations(group_keys, 2)
    else:
        by_term: dict[str, list[str]] = defaultdict(list)
        for key in group_keys:
            for term in signatures[key]:
                by_term[term].append(key)
        pairs: set[tuple[str, str]] = set()
        for keys in by_term.values():
            if len(keys) <= max(2, len(group_keys) // 8):
                pairs.update(combinations(keys, 2))
        candidates = iter(sorted(pairs))

    parent = {key: key for key in group_keys}

    def find(key: str) -> str:
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    for left, right in candidates:
        shared = signatures[left] & signatures[right]
        if not shared:
            continue
        union = signatures[left] | signatures[right]
        lexical_similarity = len(shared) / len(union) if union else 0.0
        embedding_similarity = _cosine(centroids[left], centroids[right])
        if lexical_similarity >= 0.34 or (
            lexical_similarity >= 0.1 and embedding_similarity >= 0.78
        ):
            left_root = find(left)
            right_root = find(right)
            if left_root != right_root:
                parent[max(left_root, right_root)] = min(left_root, right_root)

    merged: dict[str, list[AnalystRecord]] = defaultdict(list)
    for key in group_keys:
        merged[find(key)].extend(initial[key])
    return [(key, merged[key]) for key in sorted(merged)]


def _as_utc(value: datetime | str | None) -> datetime | None:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _freshness_and_trend(
    records: Sequence[AnalystRecord], now: datetime
) -> tuple[float, float, TrendLabel]:
    ages: list[float] = []
    recent_count = 0
    previous_count = 0
    for record in records:
        published = _as_utc(record.published_at) or _as_utc(record.fetched_at)
        if published is None:
            continue
        age_days = max(0.0, (now - published).total_seconds() / 86400)
        ages.append(age_days)
        if age_days <= 30:
            recent_count += 1
        elif age_days <= 90:
            previous_count += 1

    freshness = (
        sum(math.exp(-age / 90.0) for age in ages) / len(records)
        if records
        else 0.0
    )
    trend_signal = math.tanh(
        (recent_count - previous_count) / max(1, recent_count + previous_count)
    )
    if trend_signal >= 0.65:
        label: TrendLabel = "breakout"
    elif trend_signal >= 0.2:
        label = "rising"
    elif trend_signal <= -0.2:
        label = "declining"
    else:
        label = "steady"
    return freshness, trend_signal, label


def _complaint_phrases(records: Sequence[AnalystRecord]) -> list[str]:
    phrases: dict[str, str] = {}
    counts: Counter[str] = Counter()
    for record in records:
        raw = record.problem.strip() or record.summary.strip() or record.text.strip()
        sentences = re.split(r"(?<=[.!?])\s+", raw)
        for sentence in sentences:
            cleaned = " ".join(sentence.split()).strip(" -:;.")
            if not cleaned:
                continue
            key = " ".join(sorted(_tokens(cleaned)))
            if not key:
                key = cleaned.casefold()
            counts[key] += 1
            phrases.setdefault(key, cleaned)
    recurring = sorted(
        (key for key, count in counts.items() if count >= 2),
        key=lambda key: (-counts[key], key),
    )
    if recurring:
        return [f"Recurring complaint: {phrases[key][:240]}" for key in recurring[:3]]
    unique_phrases = sorted(set(phrases.values()), key=lambda phrase: phrase.casefold())
    if unique_phrases:
        return [f"Validate reported need: {phrase[:240]}" for phrase in unique_phrases[:3]]
    return ["Collect clearer source evidence describing the user problem."]


def _pain_intensity(records: Sequence[AnalystRecord]) -> float:
    if not records:
        return 0.0
    cue_count = sum(
        sum(cue in f"{record.problem} {record.summary}".casefold() for cue in _PAIN_CUES)
        for record in records
    )
    return min(1.0, cue_count / (2 * len(records)))


def cluster_niches(
    records: Sequence[AnalystRecord],
    *,
    min_niche_cards: int = 3,
    min_sources: int = 3,
    limit: int = 10,
    now: datetime | None = None,
) -> list[NicheResult]:
    """Group source-backed signals, extract evidence-based gaps, and rank niches."""
    if min_niche_cards <= 0 or min_sources <= 0 or limit <= 0:
        raise ValueError("niche thresholds and limit must be greater than zero")
    eligible = [
        record
        for record in records
        if record.card_id and record.url and record.evidence_ids
    ]
    current_time = now or datetime.now(UTC)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=UTC)
    else:
        current_time = current_time.astimezone(UTC)

    results: list[tuple[tuple[float, float, int, int, str], NicheResult]] = []
    for topic, grouped_records in _group_records(eligible):
        card_count = len({record.card_id for record in grouped_records})
        source_count = len({record.url for record in grouped_records})
        if card_count < min_niche_cards or source_count < min_sources:
            continue

        platforms = {record.source.casefold() for record in grouped_records if record.source}
        evidence_ids = sorted(
            {evidence_id for record in grouped_records for evidence_id in record.evidence_ids}
        )
        freshness, trend_signal, trend_label = _freshness_and_trend(
            grouped_records, current_time
        )
        pain_intensity = _pain_intensity(grouped_records)
        niche_id = "niche_" + hashlib.sha256(topic.encode("utf-8")).hexdigest()[:16]
        niche = NicheResult(
            id=niche_id,
            name=topic.replace("-", " ").replace("_", " ").title(),
            size=card_count,
            trend_slope=round(trend_signal, 4),
            trend_label=trend_label,
            status="crowded" if card_count >= 50 else "active",
            gaps=_complaint_phrases(grouped_records),
            trend_signal=round(trend_signal, 4),
            card_count=card_count,
            freshness_score=round(freshness, 4),
            platform_diversity=len(platforms),
            evidence_ids=evidence_ids,
            source_count=source_count,
            pain_intensity=round(pain_intensity, 4),
        )
        rank = (
            pain_intensity,
            freshness,
            len(platforms),
            card_count,
            niche.name.casefold(),
        )
        results.append((rank, niche))

    results.sort(
        key=lambda result: (
            -result[0][0],
            -result[0][1],
            -result[0][2],
            -result[0][3],
            result[0][4],
        )
    )
    return [niche for _, niche in results[:limit]]
