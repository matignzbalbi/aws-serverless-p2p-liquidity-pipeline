"""Transform raw CriptoYa multi-exchange snapshots into normalized PyArrow tables."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import pyarrow as pa
from pydantic import ValidationError

from p2p_analytics.clients.criptoya import CriptoYaSnapshot
from p2p_analytics.logging_utils import get_logger
from p2p_analytics.schemas import EXCHANGE_QUOTES_ARROW_SCHEMA, CriptoYaQuote

logger = get_logger(__name__)


@dataclass(frozen=True)
class QuotesSummary:
    """High-level quality and spread summary for a CriptoYa snapshot."""

    total_exchanges: int
    valid_two_sided_exchanges: int
    skipped_entries: int
    lowest_total_ask_exchange: str | None
    lowest_total_ask: float | None
    highest_total_bid_exchange: str | None
    highest_total_bid: float | None


def _is_positive(value: float | None) -> bool:
    return value is not None and value > 0


def transform_criptoya_quotes(
    snapshot: CriptoYaSnapshot,
    *,
    run_id: str,
    ingestion_ts_utc: datetime,
    binance_p2p_ref_ask: float | None = None,
    binance_p2p_ref_bid: float | None = None,
) -> tuple[pa.Table, QuotesSummary]:
    """Normalize CriptoYa quotes, guard zero/one-sided quotes, and compute arbitrage spreads."""
    rows: list[dict[str, Any]] = []
    skipped_entries = 0
    valid_two_sided = 0

    best_ask_ex: str | None = None
    best_ask_val: float | None = None
    best_bid_ex: str | None = None
    best_bid_val: float | None = None

    for exchange_name in sorted(snapshot.raw_quotes.keys()):
        raw_entry = snapshot.raw_quotes[exchange_name]
        if not isinstance(raw_entry, dict):
            skipped_entries += 1
            logger.warning(
                "Skipping non-object CriptoYa exchange entry.",
                extra={
                    "event": "criptoya_entry_skipped",
                    "source": "criptoya",
                    "exchange": exchange_name,
                },
            )
            continue

        try:
            quote = CriptoYaQuote.model_validate(raw_entry)
        except ValidationError as exc:
            skipped_entries += 1
            logger.warning(
                "Skipping malformed CriptoYa exchange entry.",
                extra={
                    "event": "criptoya_entry_skipped",
                    "source": "criptoya",
                    "exchange": exchange_name,
                    "error_count": len(exc.errors()),
                },
            )
            continue

        is_valid_two_sided = _is_positive(quote.ask) and _is_positive(quote.bid)
        is_valid_total_two_sided = _is_positive(quote.totalAsk) and _is_positive(
            quote.totalBid
        )
        if is_valid_two_sided:
            valid_two_sided += 1

        quote_ts_utc = (
            datetime.fromtimestamp(quote.time, tz=timezone.utc)
            if quote.time is not None and quote.time > 0
            else None
        )
        quote_age_seconds = (
            round((ingestion_ts_utc - quote_ts_utc).total_seconds(), 2)
            if quote_ts_utc is not None
            else None
        )

        mid_price = (
            round((quote.ask + quote.bid) / 2.0, 6)  # type: ignore[operator]
            if is_valid_two_sided
            else None
        )
        spread_abs_ars = (
            round(quote.ask - quote.bid, 6)  # type: ignore[operator]
            if is_valid_two_sided
            else None
        )
        spread_pct = (
            round(((quote.ask - quote.bid) / quote.bid) * 100.0, 6)  # type: ignore[operator]
            if is_valid_two_sided
            else None
        )

        total_spread_abs_ars = (
            round(quote.totalAsk - quote.totalBid, 6)  # type: ignore[operator]
            if is_valid_total_two_sided
            else None
        )
        total_spread_pct = (
            round(((quote.totalAsk - quote.totalBid) / quote.totalBid) * 100.0, 6)  # type: ignore[operator]
            if is_valid_total_two_sided
            else None
        )

        ask_fee_pct = (
            round(((quote.totalAsk - quote.ask) / quote.ask) * 100.0, 6)  # type: ignore[operator]
            if _is_positive(quote.ask) and _is_positive(quote.totalAsk)
            else None
        )
        bid_fee_pct = (
            round(((quote.bid - quote.totalBid) / quote.bid) * 100.0, 6)  # type: ignore[operator]
            if _is_positive(quote.bid) and _is_positive(quote.totalBid)
            else None
        )

        arb_buy_p2p_sell_exchange_pct = (
            round(
                ((quote.totalBid - binance_p2p_ref_ask) / binance_p2p_ref_ask) * 100.0,  # type: ignore[operator]
                6,
            )
            if _is_positive(quote.totalBid) and _is_positive(binance_p2p_ref_ask)
            else None
        )
        arb_buy_exchange_sell_p2p_pct = (
            round(
                ((binance_p2p_ref_bid - quote.totalAsk) / quote.totalAsk) * 100.0,  # type: ignore[operator]
                6,
            )
            if _is_positive(quote.totalAsk) and _is_positive(binance_p2p_ref_bid)
            else None
        )

        if _is_positive(quote.totalAsk) and (
            best_ask_val is None or quote.totalAsk < best_ask_val  # type: ignore[operator]
        ):
            best_ask_val = quote.totalAsk
            best_ask_ex = exchange_name

        if _is_positive(quote.totalBid) and (
            best_bid_val is None or quote.totalBid > best_bid_val  # type: ignore[operator]
        ):
            best_bid_val = quote.totalBid
            best_bid_ex = exchange_name

        rows.append(
            {
                "run_id": run_id,
                "ingestion_ts_utc": ingestion_ts_utc,
                "asset": snapshot.asset,
                "fiat": snapshot.fiat,
                "query_volume_asset": snapshot.volume,
                "exchange": exchange_name.lower(),
                "is_p2p_exchange": exchange_name.lower().endswith("p2p"),
                "quote_ts_utc": quote_ts_utc,
                "quote_age_seconds": quote_age_seconds,
                "ask": quote.ask,
                "total_ask": quote.totalAsk,
                "bid": quote.bid,
                "total_bid": quote.totalBid,
                "is_valid_two_sided": is_valid_two_sided,
                "is_valid_total_two_sided": is_valid_total_two_sided,
                "mid_price": mid_price,
                "spread_abs_ars": spread_abs_ars,
                "spread_pct": spread_pct,
                "total_spread_abs_ars": total_spread_abs_ars,
                "total_spread_pct": total_spread_pct,
                "ask_fee_pct": ask_fee_pct,
                "bid_fee_pct": bid_fee_pct,
                "binance_p2p_ref_ask": binance_p2p_ref_ask,
                "binance_p2p_ref_bid": binance_p2p_ref_bid,
                "arb_buy_p2p_sell_exchange_pct": arb_buy_p2p_sell_exchange_pct,
                "arb_buy_exchange_sell_p2p_pct": arb_buy_exchange_sell_p2p_pct,
            }
        )

    table = pa.Table.from_pylist(rows, schema=EXCHANGE_QUOTES_ARROW_SCHEMA)
    summary = QuotesSummary(
        total_exchanges=len(rows),
        valid_two_sided_exchanges=valid_two_sided,
        skipped_entries=skipped_entries,
        lowest_total_ask_exchange=best_ask_ex,
        lowest_total_ask=best_ask_val,
        highest_total_bid_exchange=best_bid_ex,
        highest_total_bid=best_bid_val,
    )
    return table, summary
