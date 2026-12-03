"""Redis cache wrappers and rate limiting for the Gateway service."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Protocol

from redis import Redis
from redis.exceptions import RedisError

from libs.schemas import StudentProfile


class RedisLike(Protocol):
    """Minimal Redis client interface used by caches, rate limiter, and readiness."""

    def get(self, name: str) -> Any: ...

    def set(self, name: str, value: str, ex: int | None = None) -> Any: ...

    def incr(self, name: str) -> int: ...

    def expire(self, name: str, time: int) -> Any: ...

    def ping(self) -> Any: ...


def create_redis_client(redis_url: str) -> Redis:
    """Create a Redis client from REDIS_URL."""
    if not redis_url:
        raise RuntimeError("REDIS_URL environment variable is not set.")
    return Redis.from_url(redis_url, decode_responses=True)


def compute_profile_hash(profile: StudentProfile) -> str:
    """Compute a deterministic SHA-256 hex digest of canonical sorted profile JSON."""
    payload = profile.model_dump(mode="json")
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class _BaseRedisJsonCache:
    """Shared JSON get/set operations backed by Redis."""

    def __init__(self, client: RedisLike) -> None:
        self._client = client

    def get_json(self, key: str) -> tuple[dict[str, Any] | None, bool]:
        """Fetch JSON payload from Redis, returning (payload, cache_hit)."""
        try:
            raw = self._client.get(key)
        except RedisError:
            return None, False
        if raw is None:
            return None, False
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        if not isinstance(raw, str):
            return None, False
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return None, False
        if not isinstance(parsed, dict):
            return None, False
        return parsed, True

    def set_json(
        self, key: str, payload: dict[str, Any], ttl_seconds: int = 3600
    ) -> None:
        """Serialize and store a JSON dictionary in Redis with TTL."""
        serialized = json.dumps(payload, sort_keys=True)
        self._client.set(key, serialized, ex=ttl_seconds)


class VerdictCache(_BaseRedisJsonCache):
    """Cache for computed idea verdicts keyed by idea, profile hash, and rubric version."""

    @staticmethod
    def make_verdict_key(
        idea_id: str, profile_hash: str, rubric_version: str
    ) -> str:
        """Build deterministic cache key for a verdict entry."""
        return f"verdict:{idea_id}:{profile_hash}:{rubric_version}"


class RetrievalCache(_BaseRedisJsonCache):
    """Cache for KB retrieval results keyed by query and filters."""

    @staticmethod
    def make_retrieval_key(query: str, filters: dict[str, Any] | None = None) -> str:
        """Build deterministic cache key for a retrieval query."""
        raw = json.dumps(
            {"query": query, "filters": filters or {}},
            sort_keys=True,
            separators=(",", ":"),
        )
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        return f"retrieval:{digest}"


class FixedWindowRateLimiter:
    """Lightweight Redis-backed fixed-window rate limiter."""

    def __init__(
        self,
        client: RedisLike,
        max_requests: int = 60,
        window_seconds: int = 60,
    ) -> None:
        self._client = client
        self._max_requests = max_requests
        self._window_seconds = window_seconds

    def is_allowed(self, identifier: str) -> bool:
        """Increment request counter for identifier and return True if within limit."""
        key = f"ratelimit:{identifier}"
        try:
            count = int(self._client.incr(key))
            if count == 1:
                self._client.expire(key, self._window_seconds)
            return count <= self._max_requests
        except RedisError:
            # Fail open on transient cache outage; /ready surfaces Redis health.
            return True
