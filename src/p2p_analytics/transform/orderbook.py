"""Transform raw Binance P2P BUY/SELL snapshots into normalized PyArrow tables."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

import pyarrow as pa
from pydantic import ValidationError

from p2p_analytics.clients.binance_p2p import BinanceP2PSnapshot
from p2p_analytics.logging_utils import get_logger
from p2p_analytics.schemas import P2P_ORDERBOOK_ARROW_SCHEMA, BinanceAdItem

logger = get_logger(__name__)


@dataclass(frozen=True)
class OrderbookSummary:
    """High-level spread and depth metrics extracted from a Binance P2P snapshot."""

    valid_rows: int
    skipped_rows: int
    promoted_rows: int
    best_ask: float | None
    best_bid: float | None
    mid_price: float | None
    spread_abs_ars: float | None
    spread_pct: float | None
    ask_liquidity_usdt: float
    bid_liquidity_usdt: float
    ask_liquidity_ars: float
    bid_liquidity_ars: float


def _select_best_price(
    rows: list[dict[str, Any]],
    *,
    quote_side: str,
) -> float | None:
    """Compute best organic price (excluding promoted ads, with fallback if all promoted)."""
    side_rows = [row for row in rows if row["quote_side"] == quote_side]
    if not side_rows:
        return None
    organic = [row["price"] for row in side_rows if not row["is_promoted"]]
    candidates = organic if organic else [row["price"] for row in side_rows]
    return min(candidates) if quote_side == "ASK" else max(candidates)


def transform_binance_orderbook(
    snapshot: BinanceP2PSnapshot,
    *,
    run_id: str,
    ingestion_ts_utc: datetime,
) -> tuple[pa.Table, OrderbookSummary]:
    """Normalize BUY (ask) and SELL (bid) Binance P2P ads and enrich spread/liquidity metrics."""
    rows: list[dict[str, Any]] = []
    skipped_rows = 0
    promoted_rows = 0
    publisher_filter = snapshot.publisher_type or "all"

    side_payloads = (
        ("BUY", "ASK", snapshot.buy_raw),
        ("SELL", "BID", snapshot.sell_raw),
    )

    for request_side, quote_side, raw_side in side_payloads:
        total_market_ads = raw_side.get("total")
        try:
            total_market_ads_int = (
                int(total_market_ads) if total_market_ads is not None else None
            )
        except (TypeError, ValueError):
            total_market_ads_int = None

        items = raw_side.get("data") or []
        for rank, raw_item in enumerate(items, start=1):
            try:
                parsed = BinanceAdItem.model_validate(raw_item)
            except ValidationError as exc:
                skipped_rows += 1
                logger.warning(
                    "Skipping malformed Binance P2P ad item.",
                    extra={
                        "event": "binance_ad_skipped",
                        "source": "binance_p2p",
                        "request_side": request_side,
                        "rank": rank,
                        "error_count": len(exc.errors()),
                    },
                )
                continue

            adv = parsed.adv
            advertiser = parsed.advertiser
            is_promoted = parsed.privilegeType is not None
            if is_promoted:
                promoted_rows += 1

            method_ids: list[str] = []
            method_names: list[str] = []
            seen_ids: set[str] = set()
            for method in adv.tradeMethods:
                mid = method.normalized_identifier
                if mid not in seen_ids:
                    seen_ids.add(mid)
                    method_ids.append(mid)
                    method_names.append(method.display_name)

            liquidity_ars = (
                round(adv.price * adv.tradableQuantity, 2)
                if adv.tradableQuantity is not None
                else None
            )

            rows.append(
                {
                    "run_id": run_id,
                    "ingestion_ts_utc": ingestion_ts_utc,
                    "asset": adv.asset.upper(),
                    "fiat": adv.fiatUnit.upper(),
                    "publisher_filter": publisher_filter,
                    "request_side": request_side,
                    "quote_side": quote_side,
                    "adv_trade_type": adv.tradeType.upper(),
                    "rank": rank,
                    "total_market_ads": total_market_ads_int,
                    "adv_no": adv.advNo,
                    "price": adv.price,
                    "is_promoted": is_promoted,
                    "privilege_type": parsed.privilegeType,
                    "classify": adv.classify,
                    "is_tradable": adv.isTradable,
                    "surplus_amount": adv.surplusAmount,
                    "tradable_quantity": adv.tradableQuantity,
                    "liquidity_ars": liquidity_ars,
                    "min_single_trans_amount_ars": adv.minSingleTransAmount,
                    "max_single_trans_amount_ars": adv.maxSingleTransAmount,
                    "dynamic_max_single_trans_amount_ars": adv.dynamicMaxSingleTransAmount,
                    "pay_time_limit_min": adv.payTimeLimit,
                    "payment_methods": method_ids,
                    "payment_method_names": method_names,
                    "payment_methods_csv": ",".join(method_ids),
                    "payment_method_count": len(method_ids),
                    "advertiser_user_no": advertiser.userNo,
                    "advertiser_nickname": advertiser.nickName,
                    "advertiser_user_type": advertiser.userType,
                    "advertiser_month_orders": advertiser.monthOrderCount,
                    "advertiser_month_finish_rate": advertiser.monthFinishRate,
                    "advertiser_positive_rate": advertiser.positiveRate,
                    "advertiser_pro_merchant": advertiser.proMerchant,
                    "snapshot_best_ask": None,
                    "snapshot_best_bid": None,
                    "snapshot_mid_price": None,
                    "snapshot_spread_abs_ars": None,
                    "snapshot_spread_pct": None,
                    "price_vs_mid_pct": None,
                }
            )

    best_ask = _select_best_price(rows, quote_side="ASK")
    best_bid = _select_best_price(rows, quote_side="BID")

    mid_price: float | None = None
    spread_abs_ars: float | None = None
    spread_pct: float | None = None

    if best_ask is not None and best_bid is not None and best_bid > 0:
        mid_price = round((best_ask + best_bid) / 2.0, 6)
        spread_abs_ars = round(best_ask - best_bid, 6)
        spread_pct = round(((best_ask - best_bid) / best_bid) * 100.0, 6)

    for row in rows:
        row["snapshot_best_ask"] = best_ask
        row["snapshot_best_bid"] = best_bid
        row["snapshot_mid_price"] = mid_price
        row["snapshot_spread_abs_ars"] = spread_abs_ars
        row["snapshot_spread_pct"] = spread_pct
        if mid_price and mid_price > 0:
            row["price_vs_mid_pct"] = round(
                ((row["price"] - mid_price) / mid_price) * 100.0, 6
            )

    ask_liq_usdt = round(
        sum(
            row["tradable_quantity"] or 0.0
            for row in rows
            if row["quote_side"] == "ASK"
        ),
        2,
    )
    bid_liq_usdt = round(
        sum(
            row["tradable_quantity"] or 0.0
            for row in rows
            if row["quote_side"] == "BID"
        ),
        2,
    )
    ask_liq_ars = round(
        sum(row["liquidity_ars"] or 0.0 for row in rows if row["quote_side"] == "ASK"),
        2,
    )
    bid_liq_ars = round(
        sum(row["liquidity_ars"] or 0.0 for row in rows if row["quote_side"] == "BID"),
        2,
    )

    table = pa.Table.from_pylist(rows, schema=P2P_ORDERBOOK_ARROW_SCHEMA)
    summary = OrderbookSummary(
        valid_rows=len(rows),
        skipped_rows=skipped_rows,
        promoted_rows=promoted_rows,
        best_ask=best_ask,
        best_bid=best_bid,
        mid_price=mid_price,
        spread_abs_ars=spread_abs_ars,
        spread_pct=spread_pct,
        ask_liquidity_usdt=ask_liq_usdt,
        bid_liquidity_usdt=bid_liq_usdt,
        ask_liquidity_ars=ask_liq_ars,
        bid_liquidity_ars=bid_liq_ars,
    )
    return table, summary
