"""Deterministic Redis verdict cache helpers for Module M3 (Orchestrator)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Protocol

from redis.exceptions import RedisError

from libs.schemas import StudentProfile
from services.critic.src.rubric_loader import load_rubrics
from services.gateway.src.cache import (
    RedisLike,
    VerdictCache,
    compute_profile_hash,
    create_redis_client,
)


class VerdictCacheProtocol(Protocol):
    """Minimal injectable JSON cache interface for Orchestrator workflows."""

    def get_json(self, key: str) -> tuple[dict[str, Any] | None, bool]: ...

    def set_json(
        self, key: str, payload: dict[str, Any], ttl_seconds: int = 3600
    ) -> None: ...


class SafeRedisVerdictCache:
    """Fail-open Redis JSON cache wrapper over Gateway's VerdictCache."""

    def __init__(self, redis_client: RedisLike) -> None:
        self._cache = VerdictCache(redis_client)

    @classmethod
    def from_url(cls, redis_url: str) -> SafeRedisVerdictCache:
        return cls(create_redis_client(redis_url))

    def get_json(self, key: str) -> tuple[dict[str, Any] | None, bool]:
        return self._cache.get_json(key)

    def set_json(
        self, key: str, payload: dict[str, Any], ttl_seconds: int = 3600
    ) -> None:
        try:
            self._cache.set_json(key, payload, ttl_seconds=ttl_seconds)
        except RedisError:
            pass


def compute_rubrics_version(rubrics_dir: Path | None) -> str:
    """Compute a deterministic rubric version fingerprint across all 6 rubric YAMLs."""
    if rubrics_dir is None or not rubrics_dir.is_dir():
        return "v1"
    try:
        manifest = load_rubrics(rubrics_dir).manifest()
    except Exception:
        return "v1"
    return "|".join(f"{dim}={ver}" for dim, ver in sorted(manifest.items()))


def make_validate_cache_key(
    *,
    idea_id: str,
    idea_text: str,
    profile: StudentProfile,
    rubrics_dir: Path | None = None,
) -> str:
    """Build deterministic Redis key from idea, description, profile, and rubric."""
    norm_id = idea_id.strip().casefold()
    norm_text = " ".join(idea_text.strip().casefold().split())
    idea_canonical = json.dumps(
        {"idea_id": norm_id, "idea_text": norm_text},
        sort_keys=True,
        separators=(",", ":"),
    )
    idea_hash = hashlib.sha256(idea_canonical.encode("utf-8")).hexdigest()
    profile_hash = compute_profile_hash(profile)
    rubric_version = compute_rubrics_version(rubrics_dir)
    return VerdictCache.make_verdict_key(
        f"{norm_id}:{idea_hash}",
        profile_hash,
        rubric_version,
    )
