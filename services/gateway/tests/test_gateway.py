"""Tests for Module M2 (Gateway): auth, profiles, ideas, compare, cache, and health."""

from __future__ import annotations

import uuid
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.engine import Engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from libs.db.models import (
    Base,
    DimensionScore,
    Idea,
    IdeaVersion,
    User,
    VerdictRecord,
)
from libs.schemas import (
    DimensionScore as SchemaDimensionScore,
)
from libs.schemas import (
    GateResults,
    SensitivityResult,
    StudentProfile,
    Verdict,
)
from services.gateway.src.cache import VerdictCache, compute_profile_hash
from services.gateway.src.config import Settings, get_settings
from services.gateway.src.main import create_app
from services.gateway.src.routes.deps import get_db, get_redis


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(_type: Any, _compiler: Any, **_kw: Any) -> str:
    return "JSON"


@compiles(UUID, "sqlite")
def _compile_uuid_sqlite(_type: Any, _compiler: Any, **_kw: Any) -> str:
    return "CHAR(36)"


class FakeRedis:
    """In-memory Redis double for unit tests."""

    def __init__(self, *, healthy: bool = True) -> None:
        self.store: dict[str, str] = {}
        self.counters: dict[str, int] = {}
        self.ttls: dict[str, int] = {}
        self.healthy = healthy

    def get(self, name: str) -> str | None:
        return self.store.get(name)

    def set(self, name: str, value: str, ex: int | None = None) -> bool:
        self.store[name] = value
        if ex is not None:
            self.ttls[name] = ex
        return True

    def incr(self, name: str) -> int:
        val = self.counters.get(name, 0) + 1
        self.counters[name] = val
        return val

    def expire(self, name: str, time: int) -> bool:
        self.ttls[name] = time
        return True

    def ping(self) -> bool:
        if not self.healthy:
            raise ConnectionError("Redis unavailable")
        return True


def _create_sqlite_engine() -> Engine:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_connection: Any, _connection_record: Any) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    return engine


@pytest.fixture()
def test_ctx() -> Generator[tuple[TestClient, sessionmaker[Session], FakeRedis], None, None]:
    engine = _create_sqlite_engine()
    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    fake_redis = FakeRedis()
    test_settings = Settings(
        database_url="sqlite://",
        redis_url="redis://test:6379/0",
        jwt_secret="test-secret-key-for-unit-tests-only-32bytes",
        jwt_algorithm="HS256",
        jwt_expire_minutes=30,
        cors_origins=("*",),
        rate_limit_requests=100,
        rate_limit_window_seconds=60,
    )

    app = create_app(test_settings)

    def _override_db() -> Generator[Session, None, None]:
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    def _override_redis() -> FakeRedis:
        return fake_redis

    def _override_settings() -> Settings:
        return test_settings

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_redis] = _override_redis
    app.dependency_overrides[get_settings] = _override_settings

    with TestClient(app) as client:
        yield client, session_factory, fake_redis

    engine.dispose()


def _register_and_auth(
    client: TestClient, email: str = "builder@example.com", password: str = "secret123"
) -> tuple[str, dict[str, str]]:
    resp = client.post("/auth/register", json={"email": email, "password": password})
    assert resp.status_code == 200
    data = resp.json()
    return str(data["user_id"]), {"Authorization": f"Bearer {data['access_token']}"}


def test_health_and_ready(
    test_ctx: tuple[TestClient, sessionmaker[Session], FakeRedis],
) -> None:
    client, _, fake_redis = test_ctx

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}

    ready = client.get("/ready")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"

    fake_redis.healthy = False
    not_ready = client.get("/ready")
    assert not_ready.status_code == 503


def test_register_duplicate_login_and_bad_password(
    test_ctx: tuple[TestClient, sessionmaker[Session], FakeRedis],
) -> None:
    client, _, _ = test_ctx

    reg = client.post(
        "/auth/register",
        json={"email": "alice@example.com", "password": "strongpassword"},
    )
    assert reg.status_code == 200
    reg_body = reg.json()
    assert reg_body["access_token"]
    assert reg_body["user_id"]

    dup = client.post(
        "/auth/register",
        json={"email": "alice@example.com", "password": "strongpassword"},
    )
    assert dup.status_code == 409

    login_ok = client.post(
        "/auth/login",
        json={"email": "alice@example.com", "password": "strongpassword"},
    )
    assert login_ok.status_code == 200
    assert login_ok.json()["user_id"] == reg_body["user_id"]

    login_bad = client.post(
        "/auth/login",
        json={"email": "alice@example.com", "password": "wrongpassword"},
    )
    assert login_bad.status_code == 401


def test_profile_put_and_get_round_trip(
    test_ctx: tuple[TestClient, sessionmaker[Session], FakeRedis],
) -> None:
    client, _, _ = test_ctx
    user_id, headers = _register_and_auth(client, "profile@example.com")

    missing = client.get("/profile", headers=headers)
    assert missing.status_code == 404

    payload = {
        "skills": ["python", "fastapi", "react"],
        "weeks_available": 8,
        "hours_per_week": 15,
        "team_size": 2,
        "compute": "laptop",
        "goal": "portfolio",
        "interests": ["devtools", "ai-agents"],
    }
    put_resp = client.put("/profile", json=payload, headers=headers)
    assert put_resp.status_code == 200
    saved = StudentProfile.model_validate(put_resp.json())
    assert saved.user_id == user_id
    assert saved.hours_per_week == 15

    get_resp = client.get("/profile", headers=headers)
    assert get_resp.status_code == 200
    fetched = StudentProfile.model_validate(get_resp.json())
    assert fetched == saved


def test_cache_key_invalidation_on_profile_and_rubric() -> None:
    redis_client = FakeRedis()
    cache = VerdictCache(redis_client)

    base_profile = StudentProfile(
        user_id="user_1",
        skills=["python", "fastapi"],
        weeks_available=8,
        hours_per_week=15,
        team_size=2,
        compute="laptop",
        goal="startup",
        interests=["devtools"],
    )
    base_hash = compute_profile_hash(base_profile)
    base_key = cache.make_verdict_key("idea_1", base_hash, "v1.0")
    cache.set_json(base_key, {"verdict": "GO", "score": 74.0})

    hit_payload, cache_hit = cache.get_json(base_key)
    assert cache_hit is True
    assert hit_payload == {"verdict": "GO", "score": 74.0}

    modified_profile = base_profile.model_copy(update={"hours_per_week": 25})
    modified_hash = compute_profile_hash(modified_profile)
    assert modified_hash != base_hash
    key_after_profile_change = cache.make_verdict_key("idea_1", modified_hash, "v1.0")
    assert key_after_profile_change != base_key
    miss_payload_1, miss_hit_1 = cache.get_json(key_after_profile_change)
    assert miss_hit_1 is False
    assert miss_payload_1 is None

    key_after_rubric_change = cache.make_verdict_key("idea_1", base_hash, "v2.0")
    assert key_after_rubric_change != base_key
    miss_payload_2, miss_hit_2 = cache.get_json(key_after_rubric_change)
    assert miss_hit_2 is False
    assert miss_payload_2 is None


def test_ideas_versions_and_compare_six_dimensions(
    test_ctx: tuple[TestClient, sessionmaker[Session], FakeRedis],
) -> None:
    client, session_factory, _ = test_ctx
    user_id_str, headers = _register_and_auth(client, "ideas@example.com")
    other_id_str, _ = _register_and_auth(client, "other@example.com")
    user_uuid = uuid.UUID(user_id_str)
    other_uuid = uuid.UUID(other_id_str)

    dimensions = [
        ("demand_pain", 4.0),
        ("competition", 2.5),
        ("differentiation", 3.5),
        ("feasibility", 4.0),
        ("risk", 3.5),
        ("learning", 4.0),
    ]

    with session_factory() as db:
        now = datetime.now(UTC)
        assert db.get(User, user_uuid) is not None

        idea_a = Idea(
            user_id=user_uuid,
            title="CI Flake Triage Bot",
            source="own",
            created_at=now - timedelta(hours=2),
        )
        idea_b = Idea(
            user_id=user_uuid,
            title="Local RAG Eval Harness",
            source="generated",
            created_at=now - timedelta(hours=1),
        )
        other_idea = Idea(
            user_id=other_uuid,
            title="Private Competitor Idea",
            source="own",
            created_at=now,
        )
        db.add_all([idea_a, idea_b, other_idea])
        db.flush()

        ver_a1 = IdeaVersion(
            idea_id=idea_a.id,
            version=1,
            text="Initial CI triage prompt.",
            created_at=now - timedelta(minutes=90),
        )
        ver_a2 = IdeaVersion(
            idea_id=idea_a.id,
            version=2,
            text="Focused on GitHub Actions monorepos.",
            created_at=now - timedelta(minutes=30),
        )
        ver_b1 = IdeaVersion(
            idea_id=idea_b.id,
            version=1,
            text="Offline regression harness for agent traces.",
            created_at=now - timedelta(minutes=20),
        )
        db.add_all([ver_a1, ver_a2, ver_b1])
        db.flush()

        vd_a1 = VerdictRecord(
            version_id=ver_a1.id,
            run_id="run_a1",
            verdict="PIVOT",
            stability="BORDERLINE",
            score=62.0,
            confidence=0.72,
            payload={},
            created_at=now - timedelta(minutes=80),
        )
        vd_a2 = VerdictRecord(
            version_id=ver_a2.id,
            run_id="run_a2",
            verdict="GO",
            stability="BORDERLINE",
            score=70.5,
            confidence=0.80,
            payload={},
            created_at=now - timedelta(minutes=25),
        )
        vd_b1 = VerdictRecord(
            version_id=ver_b1.id,
            run_id="run_b1",
            verdict="GO",
            stability="STABLE",
            score=78.0,
            confidence=0.86,
            payload={},
            created_at=now - timedelta(minutes=15),
        )
        db.add_all([vd_a1, vd_a2, vd_b1])
        db.flush()

        for vd, delta in ((vd_a2, 0.0), (vd_b1, 0.5)):
            for dim_name, dim_score in dimensions:
                db.add(
                    DimensionScore(
                        verdict_id=vd.id,
                        dimension=dim_name,
                        score=min(5.0, dim_score + delta),
                        confidence=0.8,
                        evidence=[f"ev_{dim_name}"],
                        reason=f"Evidence-backed score for {dim_name}.",
                        rubric_version="v1.0",
                        model="test-scorer",
                    )
                )
        db.commit()
        idea_a_id = str(idea_a.id)
        idea_b_id = str(idea_b.id)
        other_idea_id = str(other_idea.id)

    list_resp = client.get("/ideas", headers=headers)
    assert list_resp.status_code == 200
    ideas_body = list_resp.json()["ideas"]
    assert len(ideas_body) == 2
    assert {item["id"] for item in ideas_body} == {idea_a_id, idea_b_id}
    idea_a_entry = next(item for item in ideas_body if item["id"] == idea_a_id)
    assert idea_a_entry["latest_version"]["version"] == 2
    assert idea_a_entry["latest_verdict"]["score"] == 70.5

    versions_resp = client.get(f"/ideas/{idea_a_id}/versions", headers=headers)
    assert versions_resp.status_code == 200
    versions_body = versions_resp.json()
    assert [v["version"] for v in versions_body["versions"]] == [1, 2]
    assert versions_body["versions"][1]["verdicts"][0]["verdict"] == "GO"

    forbidden_resp = client.get(f"/ideas/{other_idea_id}/versions", headers=headers)
    assert forbidden_resp.status_code == 403

    not_found_resp = client.get(f"/ideas/{uuid.uuid4()}/versions", headers=headers)
    assert not_found_resp.status_code == 404

    compare_resp = client.get(
        f"/compare?a={idea_a_id}&b={idea_b_id}",
        headers=headers,
    )
    assert compare_resp.status_code == 200
    compare_body = compare_resp.json()
    assert compare_body["a"]["latest_verdict"]["score"] == 70.5
    assert compare_body["b"]["latest_verdict"]["score"] == 78.0
    assert len(compare_body["a"]["dimension_scores"]) == 6
    assert len(compare_body["b"]["dimension_scores"]) == 6
    assert [d["dimension"] for d in compare_body["a"]["dimension_scores"]] == [
        d[0] for d in dimensions
    ]


def test_post_ideas_persists_versions_verdicts_and_dimensions(
    test_ctx: tuple[TestClient, sessionmaker[Session], FakeRedis],
) -> None:
    client, _session_factory, _ = test_ctx
    _, headers = _register_and_auth(client, "save-idea@example.com")
    dimensions = [
        ("demand_pain", 4.2),
        ("competition", 3.1),
        ("differentiation", 3.8),
        ("feasibility", 4.3),
        ("risk", 3.9),
        ("learning", 4.1),
    ]

    def _build_verdict(version: int, run_id: str, score: float, label: str) -> dict[str, Any]:
        dim_scores = [
            SchemaDimensionScore(
                dimension=dim_name,
                score=dim_score,
                confidence=0.84,
                features={},
                evidence_ids=[f"ev_{dim_name}_{version}"],
                reason=f"Verified evidence for {dim_name} v{version}.",
                rubric_version="v1.0",
                model="gemini-2.5-flash-lite",
            )
            for dim_name, dim_score in dimensions
        ]
        verdict = Verdict(
            idea_id="idea_ci_saved",
            version=version,
            run_id=run_id,
            verdict=label,
            stability="STABLE",
            score=score,
            confidence=0.84,
            gates=GateResults(
                evidence="pass",
                feasibility="pass",
                risk="pass",
                duplicate="pass",
                details={},
            ),
            weights={d: 100.0 / 6.0 for d, _ in dimensions},
            thresholds={"T_go": 70.0, "T_no": 50.0, "floor": 1.5, "min_confidence": 0.5},
            scores=dim_scores,
            weakest_dimension="competition",
            what_would_make_go=[],
            sensitivity=SensitivityResult(runs=10, flipped=0, flipped_by=[]),
            versions={"rubric": "v1", "config": "v1"},
        )
        return verdict.model_dump(mode="json")

    save_v1 = client.post(
        "/ideas",
        headers=headers,
        json={
            "title": "CI Flake Root-Cause Triage",
            "text": "Automated root-cause clustering for flaky CI logs.",
            "source": "own",
            "version": 1,
            "verdict": _build_verdict(1, "run_save_v1", 68.0, "PIVOT"),
            "evidence": [],
        },
    )
    assert save_v1.status_code == 201
    v1_body = save_v1.json()
    assert v1_body["version"] == 1
    assert v1_body["score"] == 68.0
    saved_idea_id = v1_body["idea_id"]

    save_v2 = client.post(
        "/ideas",
        headers=headers,
        json={
            "idea_id": saved_idea_id,
            "title": "CI Flake Root-Cause Triage",
            "text": "What-If: 25 hrs/week focused on GitHub Actions Python repos.",
            "source": "own",
            "version": 2,
            "verdict": _build_verdict(2, "run_save_v2", 79.5, "GO"),
            "evidence": [],
        },
    )
    assert save_v2.status_code == 201
    v2_body = save_v2.json()
    assert v2_body["idea_id"] == saved_idea_id
    assert v2_body["version"] == 2
    assert v2_body["verdict"] == "GO"

    list_resp = client.get("/ideas", headers=headers)
    assert list_resp.status_code == 200
    items = list_resp.json()["ideas"]
    assert len(items) == 1
    assert items[0]["id"] == saved_idea_id
    assert items[0]["latest_version"]["version"] == 2
    assert items[0]["latest_verdict"]["score"] == 79.5

    versions_resp = client.get(f"/ideas/{saved_idea_id}/versions", headers=headers)
    assert versions_resp.status_code == 200
    versions_data = versions_resp.json()["versions"]
    assert [v["version"] for v in versions_data] == [1, 2]
    assert versions_data[0]["verdicts"][0]["verdict"] == "PIVOT"
    assert versions_data[1]["verdicts"][0]["verdict"] == "GO"

    compare_resp = client.get(
        f"/compare?a={saved_idea_id}&b={saved_idea_id}",
        headers=headers,
    )
    assert compare_resp.status_code == 200
    assert len(compare_resp.json()["a"]["dimension_scores"]) == 6
