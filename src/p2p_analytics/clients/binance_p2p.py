"""Binance P2P orderbook client (public friendly/c2c/adv/search endpoint)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import time
from typing import Any, Callable, Literal

import requests

from p2p_analytics.clients.http import (
    ApiClientError,
    build_http_session,
    request_json_with_retry,
)
from p2p_analytics.logging_utils import get_logger
from p2p_analytics.schemas import (
    EXPECTED_BINANCE_ADV_KEYS,
    EXPECTED_BINANCE_ADVERTISER_KEYS,
    EXPECTED_BINANCE_TOP_KEYS,
    BinanceSearchResponse,
    SchemaDriftReport,
    detect_schema_drift,
)

logger = get_logger(__name__)

BINANCE_P2P_SEARCH_URL = (
    "https://p2p.binance.com/bapi/c2c/v2/friendly/c2c/adv/search"
)
TradeSide = Literal["BUY", "SELL"]


@dataclass(frozen=True)
class BinanceP2PSnapshot:
    """Raw paired BUY + SELL snapshot captured in a single ingestion run."""

    fetched_at_utc: datetime
    asset: str
    fiat: str
    rows: int
    page: int
    pay_types: tuple[str, ...]
    publisher_type: str | None
    buy_raw: dict[str, Any]
    sell_raw: dict[str, Any]
    drift_reports: tuple[SchemaDriftReport, ...]
    pages: int = 1

    def to_raw_document(self) -> dict[str, Any]:
        """Envelope stored in the S3/local raw JSON layer for full traceability."""
        return {
            "source": "binance_p2p",
            "fetched_at_utc": self.fetched_at_utc.isoformat(),
            "request_params": {
                "asset": self.asset,
                "fiat": self.fiat,
                "rows": self.rows,
                "page": self.page,
                "pages": self.pages,
                "payTypes": list(self.pay_types),
                "publisherType": self.publisher_type,
            },
            "sides": {
                "BUY": self.buy_raw,
                "SELL": self.sell_raw,
            },
        }


class BinanceP2PClient:
    """Fetch top-N BUY and SELL P2P advertisements with schema-drift awareness."""

    def __init__(
        self,
        *,
        session: requests.Session | None = None,
        timeout_seconds: float = 12.0,
        max_retries: int = 3,
        backoff_factor: float = 0.8,
        sleep_fn: Callable[[float], None] | None = None,
        endpoint_url: str = BINANCE_P2P_SEARCH_URL,
    ) -> None:
        self._session = session or build_http_session()
        self._timeout_seconds = timeout_seconds
        self._max_retries = max_retries
        self._backoff_factor = backoff_factor
        self._sleep_fn = sleep_fn
        self._endpoint_url = endpoint_url

    def fetch_side(
        self,
        *,
        asset: str = "USDT",
        fiat: str = "ARS",
        trade_type: TradeSide = "BUY",
        rows: int = 10,
        page: int = 1,
        pay_types: tuple[str, ...] = (),
        publisher_type: str | None = None,
        trans_amount: float | None = None,
    ) -> tuple[dict[str, Any], list[SchemaDriftReport]]:
        """Query a single side ('BUY' = Ask book, 'SELL' = Bid book) of Binance P2P."""
        payload: dict[str, Any] = {
            "asset": asset.upper(),
            "fiat": fiat.upper(),
            "tradeType": trade_type,
            "rows": rows,
            "page": page,
            "payTypes": list(pay_types),
            "publisherType": publisher_type,
        }
        if trans_amount is not None and trans_amount > 0:
            payload["transAmount"] = (
                str(int(trans_amount))
                if float(trans_amount).is_integer()
                else str(trans_amount)
            )

        kwargs: dict[str, Any] = {
            "source": f"binance_p2p:{trade_type}",
            "json_payload": payload,
            "timeout_seconds": self._timeout_seconds,
            "max_retries": self._max_retries,
            "backoff_factor": self._backoff_factor,
        }
        if self._sleep_fn is not None:
            kwargs["sleep_fn"] = self._sleep_fn

        raw_response = request_json_with_retry(
            self._session,
            "POST",
            self._endpoint_url,
            **kwargs,
        )

        if not isinstance(raw_response, dict):
            raise ApiClientError(
                f"Binance P2P {trade_type} returned non-object payload: {type(raw_response).__name__}"
            )

        drift_reports = self._check_schema_drift(trade_type, raw_response)
        envelope = BinanceSearchResponse.model_validate(raw_response)

        if envelope.code != "000000" or not envelope.success:
            raise ApiClientError(
                f"Binance P2P {trade_type} API error: code={envelope.code}, "
                f"success={envelope.success}, message={envelope.message}"
            )

        logger.info(
            "Fetched Binance P2P side successfully.",
            extra={
                "event": "binance_p2p_side_fetched",
                "source": "binance_p2p",
                "trade_type": trade_type,
                "asset": asset.upper(),
                "fiat": fiat.upper(),
                "publisher_type": publisher_type or "all",
                "returned_rows": len(envelope.data),
                "total_market_ads": envelope.total,
            },
        )
        return raw_response, drift_reports

    def _fetch_side_pages(
        self,
        *,
        asset: str,
        fiat: str,
        trade_type: TradeSide,
        rows: int,
        start_page: int,
        pages: int,
        pay_types: tuple[str, ...],
        publisher_type: str | None,
        inter_request_delay_seconds: float,
        trans_amount: float | None = None,
    ) -> tuple[dict[str, Any], list[SchemaDriftReport]]:
        """Fetch one or more consecutive pages for a side and deduplicate ads shifted across pages."""
        num_pages = max(1, pages)
        if num_pages == 1:
            return self.fetch_side(
                asset=asset,
                fiat=fiat,
                trade_type=trade_type,
                rows=rows,
                page=start_page,
                pay_types=pay_types,
                publisher_type=publisher_type,
                trans_amount=trans_amount,
            )

        merged_items: list[dict[str, Any]] = []
        seen_adv_nos: set[str] = set()
        all_drifts: list[SchemaDriftReport] = []
        first_envelope: dict[str, Any] = {}
        pages_fetched = 0

        for offset in range(num_pages):
            current_page = start_page + offset
            if offset > 0 and inter_request_delay_seconds > 0:
                (self._sleep_fn or time.sleep)(inter_request_delay_seconds)

            raw_page, page_drifts = self.fetch_side(
                asset=asset,
                fiat=fiat,
                trade_type=trade_type,
                rows=rows,
                page=current_page,
                pay_types=pay_types,
                publisher_type=publisher_type,
                trans_amount=trans_amount,
            )
            if offset == 0:
                first_envelope = raw_page
            all_drifts.extend(page_drifts)
            pages_fetched += 1

            page_items = raw_page.get("data") or []
            for item in page_items:
                adv_no = (item.get("adv") or {}).get("advNo") if isinstance(item, dict) else None
                if adv_no is not None:
                    adv_key = str(adv_no)
                    if adv_key in seen_adv_nos:
                        continue
                    seen_adv_nos.add(adv_key)
                merged_items.append(item)

            if len(page_items) < rows:
                break

        merged_raw = {
            **first_envelope,
            "data": merged_items,
            "pages_fetched": pages_fetched,
        }
        return merged_raw, all_drifts

    def fetch_orderbook(
        self,
        *,
        asset: str = "USDT",
        fiat: str = "ARS",
        rows: int = 10,
        page: int = 1,
        pages: int = 1,
        pay_types: tuple[str, ...] = (),
        publisher_type: str | None = None,
        inter_side_delay_seconds: float = 0.0,
        trans_amount: float | None = None,
    ) -> BinanceP2PSnapshot:
        """Fetch both BUY (ask) and SELL (bid) sides across `pages` pages in sequence."""
        buy_raw, buy_drifts = self._fetch_side_pages(
            asset=asset,
            fiat=fiat,
            trade_type="BUY",
            rows=rows,
            start_page=page,
            pages=pages,
            pay_types=pay_types,
            publisher_type=publisher_type,
            inter_request_delay_seconds=inter_side_delay_seconds,
            trans_amount=trans_amount,
        )
        if inter_side_delay_seconds > 0:
            (self._sleep_fn or time.sleep)(inter_side_delay_seconds)
        sell_raw, sell_drifts = self._fetch_side_pages(
            asset=asset,
            fiat=fiat,
            trade_type="SELL",
            rows=rows,
            start_page=page,
            pages=pages,
            pay_types=pay_types,
            publisher_type=publisher_type,
            inter_request_delay_seconds=inter_side_delay_seconds,
            trans_amount=trans_amount,
        )
        return BinanceP2PSnapshot(
            fetched_at_utc=datetime.now(timezone.utc),
            asset=asset.upper(),
            fiat=fiat.upper(),
            rows=rows,
            page=page,
            pages=max(1, pages),
            pay_types=pay_types,
            publisher_type=publisher_type,
            buy_raw=buy_raw,
            sell_raw=sell_raw,
            drift_reports=tuple(buy_drifts + sell_drifts),
        )

    @staticmethod
    def _check_schema_drift(
        trade_type: TradeSide, raw_response: dict[str, Any]
    ) -> list[SchemaDriftReport]:
        reports: list[SchemaDriftReport] = []
        top_report = detect_schema_drift(
            source="binance_p2p",
            section=f"{trade_type}.root",
            payload=raw_response,
            expected_keys=EXPECTED_BINANCE_TOP_KEYS,
        )
        if top_report.has_drift:
            reports.append(top_report)

        data_items = raw_response.get("data")
        if isinstance(data_items, list) and data_items and isinstance(data_items[0], dict):
            first = data_items[0]
            if isinstance(first.get("adv"), dict):
                adv_report = detect_schema_drift(
                    source="binance_p2p",
                    section=f"{trade_type}.data[0].adv",
                    payload=first["adv"],
                    expected_keys=EXPECTED_BINANCE_ADV_KEYS,
                )
                if adv_report.has_drift:
                    reports.append(adv_report)
            if isinstance(first.get("advertiser"), dict):
                advr_report = detect_schema_drift(
                    source="binance_p2p",
                    section=f"{trade_type}.data[0].advertiser",
                    payload=first["advertiser"],
                    expected_keys=EXPECTED_BINANCE_ADVERTISER_KEYS,
                )
                if advr_report.has_drift:
                    reports.append(advr_report)

        for report in reports:
            logger.warning(
                "Schema drift detected in Binance P2P payload.",
                extra={
                    "event": "schema_drift_detected",
                    "source": report.source,
                    "section": report.section,
                    "missing_expected_keys": list(report.missing_expected_keys),
                    "unexpected_keys": list(report.unexpected_keys),
                },
            )
        return reports
