"""CriptoYa public API client for Argentine local exchanges and P2P fallback."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

import requests

from p2p_analytics.clients.http import (
    ApiClientError,
    build_http_session,
    request_json_with_retry,
)
from p2p_analytics.logging_utils import get_logger
from p2p_analytics.schemas import (
    EXPECTED_CRIPTOYA_QUOTE_KEYS,
    SchemaDriftReport,
    detect_schema_drift,
)

logger = get_logger(__name__)

CRIPTOYA_BASE_URL = "https://criptoya.com/api"


@dataclass(frozen=True)
class CriptoYaSnapshot:
    """Raw CriptoYa multi-exchange quote snapshot."""

    fetched_at_utc: datetime
    asset: str
    fiat: str
    volume: float
    raw_quotes: dict[str, Any]
    drift_reports: tuple[SchemaDriftReport, ...]

    def to_raw_document(self) -> dict[str, Any]:
        """Envelope stored in the S3/local raw JSON layer."""
        return {
            "source": "criptoya",
            "fetched_at_utc": self.fetched_at_utc.isoformat(),
            "request_params": {
                "asset": self.asset,
                "fiat": self.fiat,
                "volume": self.volume,
            },
            "quotes": self.raw_quotes,
        }


class CriptoYaClient:
    """Fetch public USDT/ARS quotes across Argentine exchanges via CriptoYa."""

    def __init__(
        self,
        *,
        session: requests.Session | None = None,
        timeout_seconds: float = 12.0,
        max_retries: int = 3,
        backoff_factor: float = 0.8,
        sleep_fn: Callable[[float], None] | None = None,
        base_url: str = CRIPTOYA_BASE_URL,
    ) -> None:
        self._session = session or build_http_session()
        self._timeout_seconds = timeout_seconds
        self._max_retries = max_retries
        self._backoff_factor = backoff_factor
        self._sleep_fn = sleep_fn
        self._base_url = base_url.rstrip("/")

    def fetch_quotes(
        self,
        *,
        asset: str = "USDT",
        fiat: str = "ARS",
        volume: float = 500.0,
    ) -> CriptoYaSnapshot:
        """Fetch all exchange quotes for {asset}/{fiat}/{volume}."""
        volume_str = str(int(volume)) if float(volume).is_integer() else str(volume)
        url = f"{self._base_url}/{asset.upper()}/{fiat.upper()}/{volume_str}"

        kwargs: dict[str, Any] = {
            "source": "criptoya",
            "timeout_seconds": self._timeout_seconds,
            "max_retries": self._max_retries,
            "backoff_factor": self._backoff_factor,
        }
        if self._sleep_fn is not None:
            kwargs["sleep_fn"] = self._sleep_fn

        raw_response = request_json_with_retry(self._session, "GET", url, **kwargs)
        if not isinstance(raw_response, dict):
            raise ApiClientError(
                f"CriptoYa returned non-object payload: {type(raw_response).__name__}"
            )

        drift_reports: list[SchemaDriftReport] = []
        for exchange, entry in raw_response.items():
            if isinstance(entry, dict):
                report = detect_schema_drift(
                    source="criptoya",
                    section=f"quotes.{exchange}",
                    payload=entry,
                    expected_keys=EXPECTED_CRIPTOYA_QUOTE_KEYS,
                )
                if report.has_drift:
                    drift_reports.append(report)
                    logger.warning(
                        "Schema drift detected in CriptoYa exchange entry.",
                        extra={
                            "event": "schema_drift_detected",
                            "source": "criptoya",
                            "section": report.section,
                            "missing_expected_keys": list(report.missing_expected_keys),
                        },
                    )

        logger.info(
            "Fetched CriptoYa quotes successfully.",
            extra={
                "event": "criptoya_quotes_fetched",
                "source": "criptoya",
                "asset": asset.upper(),
                "fiat": fiat.upper(),
                "volume": volume,
                "exchange_count": len(raw_response),
            },
        )
        return CriptoYaSnapshot(
            fetched_at_utc=datetime.now(timezone.utc),
            asset=asset.upper(),
            fiat=fiat.upper(),
            volume=float(volume),
            raw_quotes=raw_response,
            drift_reports=tuple(drift_reports),
        )
