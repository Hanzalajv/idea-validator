"""Offline tests for the M4 safe fetch API."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from libs.schemas.api import FetchResponse
from services.tools.src.config import Settings
from services.tools.src.main import create_app


async def _public_resolver(_host: str, _port: int) -> list[str]:
    return ["93.184.216.34"]


def _settings() -> Settings:
    return Settings(
        fetch_timeout_seconds=0.2,
        fetch_max_bytes=20_000,
        max_excerpt_chars=8_000,
        rate_limit_rps=1000.0,
    )


def _client(handler: Any) -> TestClient:
    transport = httpx.MockTransport(handler)
    http_client = httpx.AsyncClient(transport=transport)
    app = create_app(_settings(), http_client=http_client, resolver=_public_resolver)
    return TestClient(app)


def test_fetch_sanitizes_html_and_returns_schema_metadata() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/html; charset=utf-8"},
            text=(
                "<html><head><title>Clean title</title><style>.x{}</style></head>"
                "<body><nav>Navigation</nav><main>Hello &amp; welcome</main>"
                "<script>alert(1)</script><footer>Footer</footer></body></html>"
            ),
        )

    with _client(handler) as client:
        response = client.post("/fetch", json={"url": "https://example.com/page"})

    assert response.status_code == 200
    parsed = FetchResponse.model_validate(response.json())
    assert parsed.text == "Hello & welcome"
    assert parsed.sanitized is True
    assert response.headers["x-page-title"] == "Clean title"
    assert response.headers["x-source-domain"] == "example.com"


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/private",
        "http://127.0.0.1/",
        "http://192.168.1.10/",
        "file:///C:/Windows/win.ini",
    ],
)
def test_fetch_blocks_local_and_private_urls(url: str) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("Blocked URL must not reach the HTTP client")

    with _client(handler) as client:
        response = client.post("/fetch", json={"url": url})
    assert response.status_code == 400


def test_fetch_blocks_hostname_resolving_to_private_ip() -> None:
    async def private_resolver(_host: str, _port: int) -> list[str]:
        return ["10.0.0.5"]

    transport = httpx.MockTransport(
        lambda _request: (_ for _ in ()).throw(
            AssertionError("Private resolution must not reach the HTTP client")
        )
    )
    http_client = httpx.AsyncClient(transport=transport)
    app = create_app(_settings(), http_client=http_client, resolver=private_resolver)
    with TestClient(app) as client:
        response = client.post("/fetch", json={"url": "https://private.example/"})
    assert response.status_code == 400


def test_fetch_pins_public_dns_result_and_preserves_host_header() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "93.184.216.34"
        assert request.headers["host"] == "example.com"
        assert request.extensions["sni_hostname"] == b"example.com"
        return httpx.Response(200, text="safe")

    with _client(handler) as client:
        response = client.post("/fetch", json={"url": "https://example.com/"})
    assert response.status_code == 200


def test_fetch_maps_timeout_to_504() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("upstream timed out")

    with _client(handler) as client:
        response = client.post("/fetch", json={"url": "https://example.com/"})
    assert response.status_code == 504
    assert "timed out" in response.json()["detail"]


def test_fetch_limits_response_bytes() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/plain"},
            content=b"x" * 100,
        )

    settings = Settings(
        fetch_timeout_seconds=0.2,
        fetch_max_bytes=12,
        max_excerpt_chars=8_000,
        rate_limit_rps=1000.0,
    )
    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app = create_app(settings, http_client=http_client, resolver=_public_resolver)
    with TestClient(app) as client:
        response = client.post("/fetch", json={"url": "https://example.com/"})
    assert response.status_code == 200
    assert len(response.json()["text"]) <= 12


def test_fetch_health_and_ready() -> None:
    with _client(lambda _request: httpx.Response(200, text="ok")) as client:
        assert client.get("/health").json() == {"status": "ok"}
        assert client.get("/ready").json() == {"status": "ready"}
