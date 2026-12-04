"""Unified retrying runner, deterministic fixture loader, and CLI entry point."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import time
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

from libs.schemas.cards import EvidenceItem, IdeaCard
from services.scouts.src.config import Settings
from services.scouts.src.github import scout_github
from services.scouts.src.hackernews import scout_hackernews
from services.scouts.src.models import ScoutItem
from services.scouts.src.reddit import scout_reddit

Connector = Callable[[str, httpx.AsyncClient, Settings], Awaitable[list[ScoutItem]]]
Sleep = Callable[[float], Awaitable[None]]
DEFAULT_FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "sample.json"


def canonical_url(url: str) -> str:
    """Normalize host/path and remove tracking parameters and fragments."""
    parsed = urlsplit(url.strip())
    hostname = (parsed.hostname or "").casefold()
    if parsed.port is not None:
        default_port = (parsed.scheme.casefold() == "http" and parsed.port == 80) or (
            parsed.scheme.casefold() == "https" and parsed.port == 443
        )
        netloc = hostname if default_port else f"{hostname}:{parsed.port}"
    else:
        netloc = hostname
    query = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.casefold().startswith("utm_") and key.casefold() not in {"ref", "source"}
    ]
    path = parsed.path.rstrip("/") or "/"
    return urlunsplit(
        (parsed.scheme.casefold(), netloc, path, urlencode(sorted(query)), "")
    )


class ScoutRunner:
    """Run all platform scouts, retry transient errors, and deduplicate results."""

    def __init__(
        self,
        client: httpx.AsyncClient | None,
        settings: Settings,
        *,
        connectors: Mapping[str, Connector] | None = None,
        max_retries: int = 2,
        backoff_seconds: float = 0.25,
        sleep: Sleep = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_retries < 0:
            raise ValueError("max_retries must not be negative")
        if backoff_seconds < 0.0:
            raise ValueError("backoff_seconds must not be negative")
        settings.validate()
        self._client = client
        self._settings = settings
        self._connectors: Mapping[str, Connector] = connectors or {
            "reddit": scout_reddit,
            "hackernews": scout_hackernews,
            "github": scout_github,
        }
        self._max_retries = max_retries
        self._backoff_seconds = backoff_seconds
        self._sleep = sleep
        self._clock = clock
        self._next_request: dict[str, float] = {}
        self._rate_lock = asyncio.Lock()
        self._dedupe_lock = asyncio.Lock()
        self._seen_urls: set[str] = set()
        self._seen_content: set[str] = set()

    async def _wait_for_rate_limit(self, platform: str) -> None:
        interval = 1.0 / self._settings.rate_limit_rps
        async with self._rate_lock:
            now = self._clock()
            next_allowed = self._next_request.get(platform, now)
            if next_allowed > now:
                await self._sleep(next_allowed - now)
                now = self._clock()
            self._next_request[platform] = max(now, next_allowed) + interval

    @staticmethod
    def _retryable(exc: httpx.HTTPError) -> bool:
        if isinstance(exc, httpx.TimeoutException):
            return True
        if isinstance(exc, httpx.HTTPStatusError):
            return exc.response.status_code == 429 or exc.response.status_code >= 500
        return isinstance(exc, httpx.TransportError)

    async def _run_connector(self, platform: str, query: str) -> list[ScoutItem]:
        if self._client is None:
            raise ValueError("An injected AsyncClient is required for live scouting")
        connector = self._connectors[platform]
        for attempt in range(self._max_retries + 1):
            await self._wait_for_rate_limit(platform)
            try:
                return await connector(query, self._client, self._settings)
            except httpx.HTTPError as exc:
                if attempt >= self._max_retries or not self._retryable(exc):
                    raise
                await self._sleep(self._backoff_seconds * (2**attempt))
        raise RuntimeError(f"Scout connector {platform} exited without a result")

    async def _deduplicate(self, items: list[ScoutItem]) -> list[ScoutItem]:
        unique: list[ScoutItem] = []
        async with self._dedupe_lock:
            for item in items:
                url_key = canonical_url(item.card.url)
                content_key = hashlib.sha256(
                    " ".join(item.card.text.casefold().split()).encode("utf-8")
                ).hexdigest()
                if url_key in self._seen_urls or content_key in self._seen_content:
                    continue
                self._seen_urls.add(url_key)
                self._seen_content.add(content_key)
                unique.append(item)
        return unique

    async def _load_fixture(self, path: Path) -> list[ScoutItem]:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
            raise ValueError("Scout fixture must contain an 'items' list")
        items: list[ScoutItem] = []
        for entry in payload["items"]:
            if not isinstance(entry, dict):
                raise ValueError("Each fixture item must contain card and evidence objects")
            card = IdeaCard.model_validate(entry.get("card"))
            evidence = EvidenceItem.model_validate(entry.get("evidence"))
            if card.id != evidence.card_id or card.source != evidence.source:
                raise ValueError("Fixture card and evidence metadata must match")
            items.append(ScoutItem(card=card, evidence=evidence))
        return await self._deduplicate(items)

    async def run(
        self,
        query: str,
        *,
        fixture: Path | None = None,
    ) -> list[ScoutItem]:
        """Run configured connectors or load a deterministic local snapshot."""
        if fixture is not None:
            return await self._load_fixture(fixture)
        if not query.strip():
            raise ValueError("A non-empty search query is required")
        result_groups = await asyncio.gather(
            *(self._run_connector(platform, query) for platform in self._connectors)
        )
        return await self._deduplicate(
            [item for group in result_groups for item in group]
        )


async def _run_cli(args: argparse.Namespace) -> list[ScoutItem]:
    settings = Settings.from_env()
    if args.fixture is not None:
        runner = ScoutRunner(None, settings)
        fixture_path = Path(args.fixture)
        return await runner.run(args.query, fixture=fixture_path)
    async with httpx.AsyncClient(follow_redirects=False) as client:
        runner = ScoutRunner(client, settings)
        return await runner.run(args.query)


def main(argv: list[str] | None = None) -> int:
    """Run scouts or load a fixture and print normalized schema objects as JSON."""
    parser = argparse.ArgumentParser(description="Run the M5 platform scouts")
    parser.add_argument("--query", default="startup idea validation")
    parser.add_argument(
        "--fixture",
        nargs="?",
        const=str(DEFAULT_FIXTURE),
        help="use a local JSON snapshot (defaults to the bundled sample)",
    )
    args = parser.parse_args(argv)
    items = asyncio.run(_run_cli(args))
    print(
        json.dumps(
            [
                {
                    "card": item.card.model_dump(mode="json"),
                    "evidence": item.evidence.model_dump(mode="json"),
                }
                for item in items
            ],
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
