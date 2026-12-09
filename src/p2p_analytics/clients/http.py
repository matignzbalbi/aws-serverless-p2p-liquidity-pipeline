"""Resilient HTTP client helpers with strict timeouts and exponential backoff."""

from __future__ import annotations

import time
from typing import Any, Callable

import requests

from p2p_analytics.logging_utils import get_logger

logger = get_logger(__name__)

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


class ApiClientError(RuntimeError):
    """Base error raised by upstream data source clients."""


class GeoBlockedError(ApiClientError):
    """Raised when an endpoint returns HTTP 451 (e.g., Binance accessed from us-east-1)."""


class RateLimitError(ApiClientError):
    """Raised when rate-limited (HTTP 429) even after retries."""


class UpstreamHttpError(ApiClientError):
    """Raised on non-2xx HTTP status or transport failure."""


class InvalidJsonError(ApiClientError):
    """Raised when response body is not valid JSON."""


def build_http_session(user_agent: str = DEFAULT_USER_AGENT) -> requests.Session:
    """Create a configured requests.Session with standard browser-like headers."""
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": user_agent,
            "Accept": "application/json",
        }
    )
    return session


def request_json_with_retry(
    session: requests.Session,
    method: str,
    url: str,
    *,
    source: str,
    json_payload: dict[str, Any] | None = None,
    timeout_seconds: float = 12.0,
    max_retries: int = 3,
    backoff_factor: float = 0.8,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> Any:
    """Execute an HTTP request returning JSON with exponential backoff on transient failures."""
    attempt = 0
    connect_timeout = min(5.0, timeout_seconds)
    timeout = (connect_timeout, timeout_seconds)

    while True:
        attempt += 1
        started = time.perf_counter()
        try:
            response = session.request(
                method=method.upper(),
                url=url,
                json=json_payload,
                timeout=timeout,
            )
            duration_ms = round((time.perf_counter() - started) * 1000, 2)

            if response.status_code == 451:
                logger.error(
                    "Upstream geo-blocked request (HTTP 451). Verify AWS region is sa-east-1 or eu-central-1.",
                    extra={
                        "event": "http_geo_blocked",
                        "source": source,
                        "url": url,
                        "status_code": 451,
                        "duration_ms": duration_ms,
                    },
                )
                raise GeoBlockedError(
                    f"{source} returned HTTP 451 (Unavailable For Legal Reasons) for {url}"
                )

            if response.status_code in RETRYABLE_STATUS_CODES:
                if attempt <= max_retries:
                    retry_after = response.headers.get("Retry-After")
                    delay = (
                        float(retry_after)
                        if retry_after and retry_after.replace(".", "", 1).isdigit()
                        else backoff_factor * (2 ** (attempt - 1))
                    )
                    logger.warning(
                        "Retryable HTTP status received; backing off before retry.",
                        extra={
                            "event": "http_retry",
                            "source": source,
                            "url": url,
                            "status_code": response.status_code,
                            "attempt": attempt,
                            "max_retries": max_retries,
                            "delay_seconds": round(delay, 2),
                            "duration_ms": duration_ms,
                        },
                    )
                    sleep_fn(delay)
                    continue

                if response.status_code == 429:
                    raise RateLimitError(
                        f"{source} rate-limited (HTTP 429) after {attempt} attempts"
                    )
                raise UpstreamHttpError(
                    f"{source} returned HTTP {response.status_code} after {attempt} attempts"
                )

            if not (200 <= response.status_code < 300):
                raise UpstreamHttpError(
                    f"{source} returned HTTP {response.status_code}: {response.text[:300]}"
                )

            try:
                body = response.json()
            except ValueError as exc:
                raise InvalidJsonError(
                    f"{source} returned invalid JSON (status={response.status_code})"
                ) from exc

            logger.info(
                "HTTP request succeeded.",
                extra={
                    "event": "http_request_ok",
                    "source": source,
                    "method": method.upper(),
                    "url": url,
                    "status_code": response.status_code,
                    "attempt": attempt,
                    "duration_ms": duration_ms,
                },
            )
            return body

        except (requests.Timeout, requests.ConnectionError) as exc:
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            if attempt <= max_retries:
                delay = backoff_factor * (2 ** (attempt - 1))
                logger.warning(
                    "Transient network/timeout error; retrying with exponential backoff.",
                    extra={
                        "event": "http_transport_retry",
                        "source": source,
                        "url": url,
                        "attempt": attempt,
                        "max_retries": max_retries,
                        "delay_seconds": round(delay, 2),
                        "duration_ms": duration_ms,
                        "error_type": type(exc).__name__,
                    },
                )
                sleep_fn(delay)
                continue
            raise UpstreamHttpError(
                f"{source} transport failure after {attempt} attempts: {exc}"
            ) from exc
