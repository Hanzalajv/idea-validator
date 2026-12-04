"""Offline tests for platform normalization and runner behavior."""

from __future__ import annotations

import httpx
import pytest

from libs.schemas.cards import EvidenceItem, IdeaCard
from services.scouts.src.config import Settings
from services.scouts.src.github import parse_github_payload
from services.scouts.src.hackernews import parse_hackernews_payload, scout_hackernews
from services.scouts.src.models import ScoutItem
from services.scouts.src.reddit import parse_reddit_payload, scout_reddit
from services.scouts.src.runner import DEFAULT_FIXTURE, ScoutRunner


@pytest.fixture()
def settings() -> Settings:
    return Settings(fetch_timeout_seconds=0.1, rate_limit_rps=1000.0)


def _check_items(items: list[ScoutItem], source: str) -> None:
    assert len(items) == 1
    card = IdeaCard.model_validate(items[0].card.model_dump())
    evidence = EvidenceItem.model_validate(items[0].evidence.model_dump())
    assert card.source == source
    assert evidence.source == source
    assert evidence.card_id == card.id


def test_reddit_normalizes_search_listing() -> None:
    items = parse_reddit_payload(
        {
            "data": {
                "children": [
                    {
                        "data": {
                            "title": "Flaky CI tests",
                            "selftext": "We spend hours debugging.",
                            "subreddit": "devops",
                            "permalink": "/r/devops/comments/abc/flaky_ci/",
                            "created_utc": 1_764_000_000,
                        }
                    }
                ]
            }
        },
        fetched_at="2026-12-04T00:00:00Z",
    )
    _check_items(items, "reddit")
    assert items[0].card.url == "https://www.reddit.com/r/devops/comments/abc/flaky_ci/"


def test_hackernews_normalizes_algolia_hit() -> None:
    items = parse_hackernews_payload(
        {
            "hits": [
                {
                    "objectID": "123",
                    "title": "Ask HN: flaky tests",
                    "story_text": "Teams need better CI diagnosis.",
                    "author": "builder",
                    "created_at": "2026-12-01T12:00:00.000Z",
                    "url": None,
                }
            ]
        },
        fetched_at="2026-12-04T00:00:00Z",
    )
    _check_items(items, "hackernews")
    assert items[0].card.url.endswith("id=123")


def test_github_normalizes_repository_and_issue_payloads() -> None:
    repos = parse_github_payload(
        {
            "items": [
                {
                    "full_name": "acme/test-tracker",
                    "description": "Groups flaky tests.",
                    "html_url": "https://github.com/acme/test-tracker",
                    "owner": {"login": "acme"},
                    "topics": ["testing", "ci"],
                    "created_at": "2026-12-01T12:00:00Z",
                }
            ]
        },
        fetched_at="2026-12-04T00:00:00Z",
    )
    _check_items(repos, "github")
    issues = parse_github_payload(
        {
            "items": [
                {
                    "title": "Flaky test report",
                    "body": "The CI test fails intermittently.",
                    "html_url": "https://github.com/acme/test-tracker/issues/1",
                    "repository_url": "https://api.github.com/repos/acme/test-tracker",
                    "created_at": "2026-12-01T12:00:00Z",
                }
            ]
        },
        fetched_at="2026-12-04T00:00:00Z",
    )
    _check_items(issues, "github")
    assert issues[0].card.customer == "acme/test-tracker"


@pytest.mark.asyncio
async def test_runner_deduplicates_urls_across_runs(settings: Settings) -> None:
    item = parse_hackernews_payload(
        {
            "hits": [
                {
                    "objectID": "same",
                    "title": "Same story",
                    "story_text": "Same story text.",
                    "url": "https://example.com/story?utm_source=hn",
                }
            ]
        },
        fetched_at="2026-12-04T00:00:00Z",
    )[0]
    calls = 0

    async def connector(
        _query: str, _client: httpx.AsyncClient, _settings: Settings
    ) -> list[ScoutItem]:
        nonlocal calls
        calls += 1
        return [item]

    async def no_wait(_seconds: float) -> None:
        return None

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _request: httpx.Response(200))
    ) as client:
        runner = ScoutRunner(
            client,
            settings,
            connectors={"fixture": connector},
            sleep=no_wait,
        )
        first = await runner.run("same")
        second = await runner.run("same")
    assert calls == 2
    assert len(first) == 1
    assert second == []


@pytest.mark.asyncio
async def test_runner_retries_transient_http_errors_with_backoff(
    settings: Settings,
) -> None:
    item = parse_hackernews_payload(
        {"hits": [{"objectID": "retry", "title": "Retry story"}]},
        fetched_at="2026-12-04T00:00:00Z",
    )[0]
    calls = 0
    delays: list[float] = []

    async def connector(
        _query: str, _client: httpx.AsyncClient, _settings: Settings
    ) -> list[ScoutItem]:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ConnectError("temporary network error")
        return [item]

    async def no_wait(delay: float) -> None:
        delays.append(delay)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _request: httpx.Response(200))
    ) as client:
        runner = ScoutRunner(
            client,
            settings,
            connectors={"fixture": connector},
            backoff_seconds=0.1,
            sleep=no_wait,
        )
        result = await runner.run("retry")
    assert calls == 2
    assert result == [item]
    assert 0.1 in delays


@pytest.mark.asyncio
async def test_bundled_fixture_loads_without_http_client(settings: Settings) -> None:
    runner = ScoutRunner(None, settings)
    items = await runner.run("unused", fixture=DEFAULT_FIXTURE)
    assert {item.card.source for item in items} == {"reddit", "hackernews", "github"}


def test_platform_sources_are_distinct() -> None:
    sources = {
        parse_reddit_payload(
            {
                "data": {
                    "children": [
                        {
                            "data": {
                                "title": "reddit",
                                "permalink": "/r/a/comments/1/a/",
                            }
                        }
                    ]
                }
            }
        )[0].card.source,
        parse_hackernews_payload(
            {"hits": [{"objectID": "1", "title": "hn"}]}
        )[0].card.source,
        parse_github_payload(
            {
                "items": [
                    {
                        "full_name": "org/repo",
                        "html_url": "https://github.com/org/repo",
                    }
                ]
            }
        )[0].card.source,
    }
    assert sources == {"reddit", "hackernews", "github"}


@pytest.mark.asyncio
async def test_hackernews_connector_uses_injected_client(settings: Settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "hn.algolia.com"
        assert request.url.params["query"] == "flaky tests"
        return httpx.Response(
            200,
            json={
                "hits": [
                    {
                        "objectID": "offline",
                        "title": "Offline test hit",
                        "story_text": "A test response.",
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        items = await scout_hackernews("flaky tests", client, settings)
    _check_items(items, "hackernews")


@pytest.mark.asyncio
async def test_reddit_connector_uses_injected_client(settings: Settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "www.reddit.com"
        return httpx.Response(
            200,
            json={
                "data": {
                    "children": [
                        {
                            "data": {
                                "title": "Offline Reddit hit",
                                "permalink": "/r/devops/comments/1/test/",
                                "selftext": "Test content.",
                            }
                        }
                    ]
                }
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        items = await scout_reddit("flaky tests", client, settings)
    _check_items(items, "reddit")
