"""GitHub repository/issue search connector and normalized payload parser."""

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

_GITHUB_REPOSITORY_SEARCH_URL = "https://api.github.com/search/repositories"


def _mapping(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _tags(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    result: list[str] = []
    for tag in value:
        if isinstance(tag, str):
            result.append(tag)
        elif isinstance(tag, Mapping) and isinstance(tag.get("name"), str):
            result.append(str(tag["name"]))
    return result


def parse_github_payload(
    payload: object, *, fetched_at: str | None = None
) -> list[ScoutItem]:
    """Parse GitHub repository or issue search results."""
    root = _mapping(payload)
    entries = root.get("items", [])
    if not isinstance(entries, list):
        return []

    items: list[ScoutItem] = []
    for raw_entry in entries:
        entry = _mapping(raw_entry)
        title = str(entry.get("title") or entry.get("full_name") or "").strip()
        url = str(entry.get("html_url", "")).strip()
        if not title or not url.startswith(("http://", "https://")):
            continue
        is_issue = "repository_url" in entry or "issue" in str(entry.get("url", ""))
        description_value = entry.get("body") if is_issue else entry.get("description")
        description = str(description_value or "").strip()
        if not description:
            description = title
        owner = _mapping(entry.get("owner"))
        repository = _mapping(entry.get("repository"))
        repository_url = str(entry.get("repository_url", "")).rstrip("/")
        issue_repository = repository_url.split("/repos/", maxsplit=1)[-1]
        customer = str(
            repository.get("full_name")
            or entry.get("full_name")
            or (issue_repository if "/repos/" in repository_url else "")
            or owner.get("login")
            or "unknown"
        )
        items.append(
            make_item(
                source="github",
                title=title,
                description=description,
                customer=customer,
                tags=_tags(entry.get("topics")) + _tags(entry.get("labels")),
                url=url,
                published_at=parse_timestamp(
                    entry.get("created_at") or entry.get("published_at")
                ),
                fetched_at=fetched_at,
                stage="launched" if not is_issue else "unknown",
            )
        )
    return items


async def scout_github(
    query: str,
    client: httpx.AsyncClient,
    settings: Settings,
    *,
    limit: int = 25,
) -> list[ScoutItem]:
    """Search GitHub repositories with an optional bearer token."""
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if settings.github_token:
        headers["Authorization"] = f"Bearer {settings.github_token}"
    payload = await request_json(
        client,
        method="GET",
        url=_GITHUB_REPOSITORY_SEARCH_URL,
        params={"q": query, "per_page": min(max(limit, 1), 100), "sort": "stars"},
        headers=headers,
        settings=settings,
    )
    return parse_github_payload(payload)
