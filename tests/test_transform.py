"""Unit tests for orderbook and exchange quote transformations, spread math, and edge cases."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest

from p2p_analytics.clients.binance_p2p import BinanceP2PSnapshot
from p2p_analytics.clients.criptoya import CriptoYaSnapshot
from p2p_analytics.schemas import (
    EXCHANGE_QUOTES_ARROW_SCHEMA,
    P2P_ORDERBOOK_ARROW_SCHEMA,
)
from p2p_analytics.transform.orderbook import transform_binance_orderbook
from p2p_analytics.transform.quotes import transform_criptoya_quotes


def test_transform_binance_orderbook_computes_organic_spread_and_liquidity(
    sample_binance_snapshot: BinanceP2PSnapshot,
    fixed_ts_utc: datetime,
) -> None:
    table, summary = transform_binance_orderbook(
        sample_binance_snapshot,
        run_id="run123",
        ingestion_ts_utc=fixed_ts_utc,
    )

    assert table.schema == P2P_ORDERBOOK_ARROW_SCHEMA
    assert table.num_rows == 4
    assert summary.valid_rows == 4
    assert summary.skipped_rows == 0
    assert summary.promoted_rows == 2

    # Organic best ask is 1752.00 (excluding promoted 1750.00), organic best bid is 1742.00 (excluding promoted 1755.50)
    assert summary.best_ask == pytest.approx(1752.00)
    assert summary.best_bid == pytest.approx(1742.00)
    assert summary.mid_price == pytest.approx(1747.00)
    assert summary.spread_abs_ars == pytest.approx(10.00)
    assert summary.spread_pct == pytest.approx((10.0 / 1742.0) * 100.0, rel=1e-5)

    rows = table.to_pylist()
    # Verify deduplicated payment methods on promoted ASK row
    promo_ask = next(r for r in rows if r["adv_no"] == "1001")
    assert promo_ask["request_side"] == "BUY"
    assert promo_ask["quote_side"] == "ASK"
    assert promo_ask["adv_trade_type"] == "SELL"
    assert promo_ask["is_promoted"] is True
    assert promo_ask["payment_methods"] == ["MercadoPagoNew"]
    assert promo_ask["payment_method_count"] == 1
    assert promo_ask["liquidity_ars"] == pytest.approx(1750.0 * 500.0)

    # Total liquidity sums both promoted and organic rows in top-N book
    assert summary.ask_liquidity_usdt == pytest.approx(1500.0)
    assert summary.bid_liquidity_usdt == pytest.approx(5400.0)


def test_transform_binance_orderbook_skips_malformed_items_gracefully(
    sample_binance_buy_raw: dict[str, Any],
    sample_binance_sell_raw: dict[str, Any],
    fixed_ts_utc: datetime,
) -> None:
    corrupted_buy = {
        **sample_binance_buy_raw,
        "data": [
            {"adv": {"advNo": "bad_row", "price": "not-a-number"}},
            *sample_binance_buy_raw["data"],
        ],
    }
    snap = BinanceP2PSnapshot(
        fetched_at_utc=fixed_ts_utc,
        asset="USDT",
        fiat="ARS",
        rows=10,
        page=1,
        pay_types=(),
        publisher_type="merchant",
        buy_raw=corrupted_buy,
        sell_raw=sample_binance_sell_raw,
        drift_reports=(),
    )

    table, summary = transform_binance_orderbook(
        snap, run_id="run_err", ingestion_ts_utc=fixed_ts_utc
    )

    assert table.num_rows == 4
    assert summary.skipped_rows == 1


def test_transform_binance_orderbook_accepts_pro_merchant_dict_object(
    sample_binance_buy_raw: dict[str, Any],
    sample_binance_sell_raw: dict[str, Any],
    fixed_ts_utc: datetime,
) -> None:
    """Real Binance P2P responses return a dict object for proMerchant instead of bool."""
    buy_with_dict_pro = {
        **sample_binance_buy_raw,
        "data": [
            {
                **sample_binance_buy_raw["data"][0],
                "advertiser": {
                    **sample_binance_buy_raw["data"][0]["advertiser"],
                    "proMerchant": {
                        "merchantLogo": "https://bin.bnbstatic.com/logo.png",
                        "merchantDescription": "",
                    },
                },
            },
            sample_binance_buy_raw["data"][1],
        ],
    }
    snap = BinanceP2PSnapshot(
        fetched_at_utc=fixed_ts_utc,
        asset="USDT",
        fiat="ARS",
        rows=10,
        page=1,
        pay_types=(),
        publisher_type="merchant",
        buy_raw=buy_with_dict_pro,
        sell_raw=sample_binance_sell_raw,
        drift_reports=(),
    )

    table, summary = transform_binance_orderbook(
        snap, run_id="run_pro", ingestion_ts_utc=fixed_ts_utc
    )

    assert table.num_rows == 4
    assert summary.skipped_rows == 0
    pro_row = next(r for r in table.to_pylist() if r["adv_no"] == "1001")
    assert pro_row["advertiser_pro_merchant"] is True


def test_transform_criptoya_quotes_guards_zero_quotes_and_computes_arbitrage(
    sample_criptoya_snapshot: CriptoYaSnapshot,
    fixed_ts_utc: datetime,
) -> None:
    table, summary = transform_criptoya_quotes(
        sample_criptoya_snapshot,
        run_id="run123",
        ingestion_ts_utc=fixed_ts_utc,
        binance_p2p_ref_ask=1752.00,
        binance_p2p_ref_bid=1742.00,
    )

    assert table.schema == EXCHANGE_QUOTES_ARROW_SCHEMA
    assert summary.total_exchanges == 5
    assert summary.valid_two_sided_exchanges == 3
    assert summary.skipped_entries == 0

    by_ex = {row["exchange"]: row for row in table.to_pylist()}

    # One-sided zero quotes must not produce ZeroDivisionError or invalid spreads
    assert by_ex["huobip2p"]["is_valid_two_sided"] is False
    assert by_ex["huobip2p"]["spread_pct"] is None
    assert by_ex["huobip2p"]["is_p2p_exchange"] is True

    assert by_ex["weexp2p"]["is_valid_two_sided"] is False
    assert by_ex["weexp2p"]["spread_pct"] is None
    assert by_ex["weexp2p"]["arb_buy_p2p_sell_exchange_pct"] is None

    # Valid two-sided local exchange (fiwind)
    fiwind = by_ex["fiwind"]
    assert fiwind["is_valid_two_sided"] is True
    assert fiwind["is_p2p_exchange"] is False
    assert fiwind["spread_abs_ars"] == pytest.approx(20.0)
    assert fiwind["spread_pct"] == pytest.approx((20.0 / 1745.0) * 100.0, rel=1e-5)
    assert fiwind["quote_age_seconds"] == pytest.approx(30.0)
    assert fiwind["arb_buy_p2p_sell_exchange_pct"] == pytest.approx(
        ((1745.0 - 1752.0) / 1752.0) * 100.0, rel=1e-5
    )
    assert fiwind["arb_buy_exchange_sell_p2p_pct"] == pytest.approx(
        ((1742.0 - 1765.0) / 1765.0) * 100.0, rel=1e-5
    )

    # Fee calculation on lemoncash (totalAsk > ask and totalBid < bid)
    lemon = by_ex["lemoncash"]
    assert lemon["ask_fee_pct"] == pytest.approx(0.5, rel=1e-3)
    assert lemon["bid_fee_pct"] == pytest.approx(0.5, rel=1e-3)
