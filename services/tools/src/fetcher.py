"""Safe asynchronous URL fetching, bounded response reading, and HTML cleanup."""

from __future__ import annotations

import asyncio
import html
import ipaddress
import re
import socket
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urlsplit, urlunsplit

import httpx

from services.tools.src.config import Settings

Resolver = Callable[[str, int], Awaitable[list[str]]]
Sleep = Callable[[float], Awaitable[None]]


class FetchError(Exception):
    """Base error for a rejected or failed fetch."""


class FetchBlockedError(FetchError):
    """Raised when a URL is not safe to fetch."""


class FetchTimeoutError(FetchError):
    """Raised when the upstream request exceeds its configured timeout."""


class FetchUpstreamError(FetchError):
    """Raised when the upstream server cannot provide a successful response."""


@dataclass(frozen=True)
class FetchResult:
    """Sanitized fetch content and response metadata."""

    url: str
    status_code: int
    text: str
    title: str
    domain: str
    fetched_at: str


class _HTMLSanitizer(HTMLParser):
    """Extract visible page text while omitting unsafe or non-content elements."""

    _OMIT_TAGS = {"script", "style", "nav", "footer"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._omit_depth = 0
        self._in_title = False
        self._text: list[str] = []
        self._title: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        _ = attrs
        if tag in self._OMIT_TAGS:
            self._omit_depth += 1
        elif tag == "title":
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        if tag in self._OMIT_TAGS and self._omit_depth:
            self._omit_depth -= 1
        elif tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title.append(data)
        elif self._omit_depth == 0:
            self._text.append(data)


class DomainRateLimiter:
    """Serialize fetch starts for each domain at the configured requests/second."""

    def __init__(
        self,
        requests_per_second: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        if requests_per_second <= 0.0:
            raise ValueError("requests_per_second must be greater than zero")
        self._interval = 1.0 / requests_per_second
        self._clock = clock
        self._sleep = sleep
        self._next_allowed: dict[str, float] = {}
        self._lock = asyncio.Lock()

    async def wait(self, domain: str) -> None:
        """Wait until the next request for domain may begin."""
        async with self._lock:
            now = self._clock()
            next_allowed = self._next_allowed.get(domain, now)
            if next_allowed > now:
                await self._sleep(next_allowed - now)
                now = self._clock()
            self._next_allowed[domain] = max(now, next_allowed) + self._interval


async def resolve_host(host: str, port: int) -> list[str]:
    """Resolve a host asynchronously so all returned addresses can be checked."""
    loop = asyncio.get_running_loop()
    entries = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(entry[4][0]) for entry in entries))


def _is_public_ip(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    return address.is_global


async def _validate_url(url: str, resolver: Resolver) -> tuple[str, int, str]:
    if len(url) > 2048:
        raise FetchBlockedError("URL is too long")
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise FetchBlockedError("URL is malformed") from exc
    if parsed.scheme.casefold() not in {"http", "https"} or not host:
        raise FetchBlockedError("Only absolute HTTP and HTTPS URLs are allowed")
    if parsed.username is not None or parsed.password is not None:
        raise FetchBlockedError("URLs containing user information are not allowed")

    normalized_host = host.rstrip(".").casefold()
    if (
        normalized_host == "localhost"
        or normalized_host.endswith(".localhost")
        or normalized_host.endswith(".local")
    ):
        raise FetchBlockedError("Local hostnames are not allowed")

    try:
        address = str(ipaddress.ip_address(normalized_host))
    except ValueError:
        try:
            addresses = await resolver(
                normalized_host,
                port or (443 if parsed.scheme == "https" else 80),
            )
        except TimeoutError as exc:
            raise FetchTimeoutError("DNS resolution timed out") from exc
        except OSError as exc:
            raise FetchBlockedError("URL hostname could not be resolved") from exc
    else:
        addresses = [address]
    if not addresses:
        raise FetchBlockedError("URL hostname did not resolve")
    if any(not _is_public_ip(address) for address in addresses):
        raise FetchBlockedError("Private or non-public IP addresses are not allowed")
    return normalized_host, port or (443 if parsed.scheme == "https" else 80), addresses[0]


def _pinned_request_target(url: str, address: str) -> tuple[str, str, bytes | None]:
    """Pin the connection URL to its validated IP while preserving host/TLS identity."""
    parsed = urlsplit(url)
    host = parsed.hostname
    if host is None:
        raise FetchBlockedError("URL is malformed")
    try:
        original_ip = ipaddress.ip_address(host)
    except ValueError:
        host_header = host.encode("idna").decode("ascii")
        is_ip_literal = False
    else:
        host_header = f"[{original_ip}]" if original_ip.version == 6 else str(original_ip)
        is_ip_literal = True
    if parsed.port is not None:
        host_header = f"{host_header}:{parsed.port}"
    ip_address = ipaddress.ip_address(address)
    address_host = f"[{ip_address}]" if ip_address.version == 6 else str(ip_address)
    if parsed.port is not None:
        address_host = f"{address_host}:{parsed.port}"
    request_url = urlunsplit(
        (parsed.scheme, address_host, parsed.path, parsed.query, "")
    )
    sni_hostname = (
        host.encode("idna")
        if parsed.scheme.casefold() == "https" and not is_ip_literal
        else None
    )
    return request_url, host_header, sni_hostname


def _sanitize(body: str, *, is_html: bool, max_chars: int) -> tuple[str, str]:
    if is_html:
        parser = _HTMLSanitizer()
        parser.feed(body)
        parser.close()
        text = " ".join(" ".join(parser._text).split())
        title = " ".join(" ".join(parser._title).split())
    else:
        text = " ".join(html.unescape(body).split())
        title = ""
    if len(text) > max_chars:
        excerpt = text[:max_chars]
        text = excerpt.rsplit(" ", 1)[0] if " " in excerpt else excerpt
    return text, title


async def fetch_url(
    url: str,
    *,
    max_chars: int,
    client: httpx.AsyncClient,
    settings: Settings,
    resolver: Resolver = resolve_host,
    rate_limiter: DomainRateLimiter | None = None,
) -> FetchResult:
    """Fetch an HTTP(S) URL safely and return a bounded, sanitized excerpt."""
    domain, _, address = await _validate_url(url, resolver)
    limiter = rate_limiter or DomainRateLimiter(settings.rate_limit_rps)
    await limiter.wait(domain)
    request_url, host_header, sni_hostname = _pinned_request_target(url, address)

    timeout = httpx.Timeout(
        settings.fetch_timeout_seconds,
        connect=settings.fetch_timeout_seconds,
        read=settings.fetch_timeout_seconds,
        write=settings.fetch_timeout_seconds,
        pool=settings.fetch_timeout_seconds,
    )
    headers = {
        "Accept": "text/html,text/plain;q=0.9,*/*;q=0.1",
        "Host": host_header,
    }
    extensions = {"sni_hostname": sni_hostname} if sni_hostname else None
    try:
        async with client.stream(
            "GET",
            request_url,
            follow_redirects=False,
            timeout=timeout,
            headers=headers,
            extensions=extensions,
        ) as response:
            if 300 <= response.status_code < 400:
                raise FetchBlockedError("Redirects are disabled")
            response.raise_for_status()
            body = bytearray()
            async for chunk in response.aiter_bytes():
                remaining = settings.fetch_max_bytes - len(body)
                if remaining <= 0:
                    break
                body.extend(chunk[:remaining])
                if len(chunk) > remaining:
                    break
            content_type = response.headers.get("content-type", "").casefold()
            encoding = response.encoding or "utf-8"
            status_code = response.status_code
    except httpx.TimeoutException as exc:
        raise FetchTimeoutError("Upstream request timed out") from exc
    except httpx.HTTPStatusError as exc:
        raise FetchUpstreamError(
            f"Upstream returned HTTP {exc.response.status_code}"
        ) from exc
    except httpx.HTTPError as exc:
        raise FetchUpstreamError("Unable to fetch upstream URL") from exc

    decoded = bytes(body).decode(encoding, errors="replace")
    is_html = "html" in content_type or bool(re.search(r"<[a-zA-Z/][^>]*>", decoded))
    text, title = _sanitize(
        decoded,
        is_html=is_html,
        max_chars=min(max_chars, settings.max_excerpt_chars),
    )
    if not text:
        raise FetchUpstreamError("Upstream response contained no readable text")

    from datetime import UTC, datetime

    title = re.sub(r"[\x00-\x1f\x7f]", "", title)[:256]
    return FetchResult(
        url=url,
        status_code=status_code,
        text=text,
        title=title,
        domain=domain,
        fetched_at=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    )
