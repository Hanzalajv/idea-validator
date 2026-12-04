"""Reddit JSON search connector and normalized payload parser."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import httpx

from services.scouts.src.config import Settings
from services.scouts.src.models import (
    ScoutItem,
    make_item,
    parse_timestamp,
    request_json,
)

_REDDIT_SEARCH_URL = "https://www.reddit.com/search.json"
_REDDIT_OAUTH_SEARCH_URL = "https://oauth.reddit.com/search"
_REDDIT_TOKEN_URL = "https://www.reddit.com/api/v1/access_token"


def _mapping(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def parse_reddit_payload(
    payload: object, *, fetched_at: str | None = None
) -> list[ScoutItem]:
    """Parse Reddit search or subreddit listing JSON."""
    root = _mapping(payload)
    data = _mapping(root.get("data"))
    children = data.get("children", [])
    if not isinstance(children, list):
        return []

    items: list[ScoutItem] = []
    for child in children:
        post = _mapping(_mapping(child).get("data"))
        title = str(post.get("title", "")).strip()
        if not title:
            continue
        permalink = str(post.get("permalink", "")).strip()
        if permalink.startswith("/"):
            url = f"https://www.reddit.com{permalink}"
        else:
            url = str(post.get("url", "")).strip()
        if not url.startswith(("http://", "https://")):
            continue
        subreddit = str(post.get("subreddit", "unknown")).strip()
        description = str(post.get("selftext", "")).strip()
        if not description:
            description = str(post.get("url", "")).strip() or title
        items.append(
            make_item(
                source="reddit",
                title=title,
                description=description,
                customer=f"r/{subreddit}",
                tags=["reddit", subreddit],
                url=url,
                published_at=parse_timestamp(post.get("created_utc")),
                fetched_at=fetched_at,
            )
        )
    return items


async def scout_reddit(
    query: str,
    client: httpx.AsyncClient,
    settings: Settings,
    *,
    limit: int = 25,
) -> list[ScoutItem]:
    """Search Reddit JSON through an injected async HTTP client."""
    headers = {"User-Agent": settings.reddit_user_agent}
    endpoint = _REDDIT_SEARCH_URL
    auth: httpx.BasicAuth | None = None
    if settings.reddit_client_id and settings.reddit_client_secret:
        auth = httpx.BasicAuth(
            settings.reddit_client_id,
            settings.reddit_client_secret,
        )
        token_payload = _mapping(
            await request_json(
                client,
                method="POST",
                url=_REDDIT_TOKEN_URL,
                data={"grant_type": "client_credentials"},
                auth=auth,
                headers=headers,
                settings=settings,
            )
        )
        access_token = token_payload.get("access_token")
        if not isinstance(access_token, str) or not access_token:
            raise ValueError("Reddit OAuth response did not contain an access token")
        headers["Authorization"] = f"Bearer {access_token}"
        endpoint = _REDDIT_OAUTH_SEARCH_URL

    payload = await request_json(
        client,
        method="GET",
        url=endpoint,
        params={"q": query, "limit": min(max(limit, 1), 100), "sort": "relevance"},
        headers=headers,
        settings=settings,
    )
    return parse_reddit_payload(payload)
