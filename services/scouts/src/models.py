"""Shared normalized result model and helpers for platform scouts."""

from __future__ import annotations

import hashlib
import html
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

import httpx

from libs.schemas.cards import EvidenceItem, IdeaCard
from services.scouts.src.config import Settings

ScoutSource = Literal["reddit", "hackernews", "github"]


@dataclass(frozen=True)
class ScoutItem:
    """One normalized idea card and its matching evidence record."""

    card: IdeaCard
    evidence: EvidenceItem


def utc_now() -> str:
    """Return a UTC timestamp in the format used by the shared card schemas."""
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def parse_timestamp(value: object) -> str | None:
    """Normalize common platform timestamps to UTC ISO-8601."""
    try:
        if isinstance(value, (int, float)):
            timestamp = datetime.fromtimestamp(value, tz=UTC)
        elif isinstance(value, str) and value.strip():
            timestamp = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
            if timestamp.tzinfo is None:
                timestamp = timestamp.replace(tzinfo=UTC)
            timestamp = timestamp.astimezone(UTC)
        else:
            return None
    except (OverflowError, OSError, ValueError):
        return None
    return timestamp.isoformat().replace("+00:00", "Z")


def stable_id(prefix: str, *parts: str) -> str:
    """Create a stable short identifier from normalized source values."""
    value = "\x1f".join(parts).encode("utf-8")
    return f"{prefix}_{hashlib.sha256(value).hexdigest()[:16]}"


def plain_text(value: str) -> str:
    """Remove simple markup and collapse whitespace in provider text."""
    without_tags = re.sub(r"<[^>]*>", " ", value)
    return " ".join(html.unescape(without_tags).split())


def make_item(
    *,
    source: ScoutSource,
    title: str,
    description: str,
    customer: str,
    tags: list[str],
    url: str,
    published_at: str | None,
    fetched_at: str | None = None,
    stage: Literal["launched", "seed", "unknown"] = "unknown",
    funding_usd: int | None = None,
) -> ScoutItem:
    """Build schema-valid IdeaCard and EvidenceItem objects from a platform hit."""
    clean_title = plain_text(title) or "Untitled signal"
    clean_description = plain_text(description)
    content = clean_description or clean_title
    timestamp = fetched_at or utc_now()
    card_id = stable_id(f"card_{source}", url)
    evidence_id = stable_id(f"ev_{source}", url, content)
    normalized_tags = list(dict.fromkeys(tag.strip().casefold() for tag in tags if tag.strip()))
    return ScoutItem(
        card=IdeaCard(
            id=card_id,
            name=clean_title[:300],
            summary=content[:500],
            problem=content[:2000],
            customer=customer.strip() or "unknown",
            niche_tags=normalized_tags[:20],
            stage=stage,
            funding_usd=funding_usd,
            source=source,
            url=url,
            published_at=published_at,
            fetched_at=timestamp,
            text=content[:8000],
        ),
        evidence=EvidenceItem(
            evidence_id=evidence_id,
            card_id=card_id,
            quote=content[:2000],
            source=source,
            url=url,
            retrieved_at=timestamp,
        ),
    )


async def request_json(
    client: httpx.AsyncClient,
    *,
    method: str,
    url: str,
    settings: Settings,
    params: Mapping[str, str | int] | None = None,
    headers: Mapping[str, str] | None = None,
    data: Mapping[str, str] | None = None,
    auth: httpx.Auth | None = None,
) -> Any:
    """Make an injected HTTP request while bounding and validating its JSON body."""
    async with client.stream(
        method,
        url,
        params=params,
        headers=headers,
        data=data,
        auth=auth,
        timeout=settings.fetch_timeout_seconds,
    ) as response:
        response.raise_for_status()
        body = bytearray()
        async for chunk in response.aiter_bytes():
            remaining = settings.fetch_max_bytes - len(body)
            if remaining <= 0 or len(chunk) > remaining:
                raise ValueError("Platform response exceeded FETCH_MAX_BYTES")
            body.extend(chunk)
    return json.loads(bytes(body))
