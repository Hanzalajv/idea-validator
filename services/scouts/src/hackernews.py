"""Hacker News Algolia search connector and normalized payload parser."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import quote

import httpx

from services.scouts.src.config import Settings
from services.scouts.src.models import (
    ScoutItem,
    make_item,
    parse_timestamp,
    request_json,
)

_ALGOLIA_SEARCH_URL = "https://hn.algolia.com/api/v1/search"


def _mapping(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def parse_hackernews_payload(
    payload: object, *, fetched_at: str | None = None
) -> list[ScoutItem]:
    """Parse Hacker News Algolia `hits` into schema-valid records."""
    root = _mapping(payload)
    hits = root.get("hits", [])
    if not isinstance(hits, list):
        return []

    items: list[ScoutItem] = []
    for raw_hit in hits:
        hit = _mapping(raw_hit)
        object_id = str(hit.get("objectID", "")).strip()
        title = str(hit.get("title", "")).strip()
        if not object_id or not title:
            continue
        url = str(hit.get("url") or hit.get("story_url") or "").strip()
        if not url.startswith(("http://", "https://")):
            url = f"https://news.ycombinator.com/item?id={quote(object_id)}"
        description = str(
            hit.get("story_text") or hit.get("comment_text") or title
        ).strip()
        items.append(
            make_item(
                source="hackernews",
                title=title,
                description=description,
                customer=str(hit.get("author", "unknown")),
                tags=["hackernews"],
                url=url,
                published_at=parse_timestamp(hit.get("created_at")),
                fetched_at=fetched_at,
                stage="launched" if hit.get("story_url") else "unknown",
            )
        )
    return items


async def scout_hackernews(
    query: str,
    client: httpx.AsyncClient,
    settings: Settings,
    *,
    limit: int = 25,
) -> list[ScoutItem]:
    """Search the Hacker News Algolia API through an injected async HTTP client."""
    payload = await request_json(
        client,
        method="GET",
        url=_ALGOLIA_SEARCH_URL,
        params={"query": query, "tags": "story", "hitsPerPage": min(max(limit, 1), 100)},
        settings=settings,
    )
    return parse_hackernews_payload(payload)
