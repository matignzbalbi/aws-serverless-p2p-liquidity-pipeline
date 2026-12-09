"""Shared pytest fixtures modeled on real Binance P2P and CriptoYa JSON responses."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest

from p2p_analytics.clients.binance_p2p import BinanceP2PSnapshot
from p2p_analytics.clients.criptoya import CriptoYaSnapshot


@pytest.fixture
def fixed_ts_utc() -> datetime:
    return datetime(2026, 12, 7, 21, 15, 0, tzinfo=timezone.utc)


@pytest.fixture
def sample_binance_buy_raw() -> dict[str, Any]:
    """Taker BUY USDT -> advertiser SELLS USDT (ASK book), including a promoted ad at #1."""
    return {
        "code": "000000",
        "message": None,
        "messageDetail": None,
        "total": 220,
        "success": True,
        "data": [
            {
                "adv": {
                    "advNo": "1001",
                    "classify": "profession",
                    "tradeType": "SELL",
                    "asset": "USDT",
                    "fiatUnit": "ARS",
                    "price": "1750.00",
                    "surplusAmount": "500.00",
                    "tradableQuantity": "500.00",
                    "minSingleTransAmount": "100000",
                    "maxSingleTransAmount": "875000",
                    "dynamicMaxSingleTransAmount": "875000",
                    "payTimeLimit": 15,
                    "isTradable": True,
                    "tradeMethods": [
                        {
                            "identifier": "MercadoPagoNew",
                            "payType": "MercadoPagoNew",
                            "tradeMethodName": "Mercadopago",
                            "tradeMethodShortName": "MP",
                        },
                        {
                            "identifier": "MercadoPagoNew",
                            "payType": "MercadoPagoNew",
                            "tradeMethodName": "Mercadopago",
                        },
                    ],
                },
                "advertiser": {
                    "userNo": "u_promo",
                    "nickName": "PromoMerchant",
                    "userType": "merchant",
                    "monthOrderCount": 1200,
                    "monthFinishRate": 0.995,
                    "positiveRate": 0.998,
                    "proMerchant": True,
                },
                "privilegeType": 1,
                "privilegeDesc": "Promoted",
            },
            {
                "adv": {
                    "advNo": "1002",
                    "classify": "profession",
                    "tradeType": "SELL",
                    "asset": "USDT",
                    "fiatUnit": "ARS",
                    "price": "1752.00",
                    "surplusAmount": "1200.50",
                    "tradableQuantity": "1000.00",
                    "minSingleTransAmount": "50000",
                    "maxSingleTransAmount": "1752000",
                    "dynamicMaxSingleTransAmount": "1752000",
                    "payTimeLimit": 15,
                    "isTradable": True,
                    "tradeMethods": [
                        {
                            "identifier": "BankArgentina",
                            "payType": "BankArgentina",
                            "tradeMethodName": "Bank Transfer (Argentina)",
                        },
                        {
                            "identifier": "LemonCash",
                            "payType": "LemonCash",
                            "tradeMethodName": "Lemon Cash",
                        },
                    ],
                },
                "advertiser": {
                    "userNo": "u_org_ask",
                    "nickName": "OrganicAsk",
                    "userType": "merchant",
                    "monthOrderCount": 850,
                    "monthFinishRate": 0.99,
                    "positiveRate": 1.0,
                    "proMerchant": False,
                },
                "privilegeType": None,
                "privilegeDesc": None,
            },
        ],
    }


@pytest.fixture
def sample_binance_sell_raw() -> dict[str, Any]:
    """Taker SELL USDT -> advertiser BUYS USDT (BID book), with promoted outlier at #1."""
    return {
        "code": "000000",
        "message": None,
        "messageDetail": None,
        "total": 210,
        "success": True,
        "data": [
            {
                "adv": {
                    "advNo": "2001",
                    "classify": "mass",
                    "tradeType": "BUY",
                    "asset": "USDT",
                    "fiatUnit": "ARS",
                    "price": "1755.50",
                    "surplusAmount": "3400.00",
                    "tradableQuantity": "3400.00",
                    "minSingleTransAmount": "3000000",
                    "maxSingleTransAmount": "5900000",
                    "dynamicMaxSingleTransAmount": "5900000",
                    "payTimeLimit": 60,
                    "isTradable": True,
                    "tradeMethods": [
                        {
                            "identifier": "MercadoPagoNew",
                            "payType": "MercadoPagoNew",
                            "tradeMethodName": "Mercadopago",
                        }
                    ],
                },
                "advertiser": {
                    "userNo": "u_promo_bid",
                    "nickName": "OutlierPromo",
                    "userType": "user",
                    "monthOrderCount": 3,
                    "monthFinishRate": 1.0,
                    "positiveRate": 0.92,
                    "proMerchant": False,
                },
                "privilegeType": 1,
                "privilegeDesc": "Promoted",
            },
            {
                "adv": {
                    "advNo": "2002",
                    "classify": "profession",
                    "tradeType": "BUY",
                    "asset": "USDT",
                    "fiatUnit": "ARS",
                    "price": "1742.00",
                    "surplusAmount": "2000.00",
                    "tradableQuantity": "2000.00",
                    "minSingleTransAmount": "200000",
                    "maxSingleTransAmount": "3484000",
                    "dynamicMaxSingleTransAmount": "3484000",
                    "payTimeLimit": 15,
                    "isTradable": True,
                    "tradeMethods": [
                        {
                            "identifier": "BankArgentina",
                            "payType": "BankArgentina",
                            "tradeMethodName": "Bank Transfer (Argentina)",
                        }
                    ],
                },
                "advertiser": {
                    "userNo": "u_org_bid",
                    "nickName": "OrganicBid",
                    "userType": "merchant",
                    "monthOrderCount": 3250,
                    "monthFinishRate": 1.0,
                    "positiveRate": 1.0,
                    "proMerchant": True,
                },
                "privilegeType": None,
                "privilegeDesc": None,
            },
        ],
    }


@pytest.fixture
def sample_binance_snapshot(
    fixed_ts_utc: datetime,
    sample_binance_buy_raw: dict[str, Any],
    sample_binance_sell_raw: dict[str, Any],
) -> BinanceP2PSnapshot:
    return BinanceP2PSnapshot(
        fetched_at_utc=fixed_ts_utc,
        asset="USDT",
        fiat="ARS",
        rows=10,
        page=1,
        pay_types=(),
        publisher_type="merchant",
        buy_raw=sample_binance_buy_raw,
        sell_raw=sample_binance_sell_raw,
        drift_reports=(),
    )


@pytest.fixture
def sample_criptoya_raw(fixed_ts_utc: datetime) -> dict[str, Any]:
    ts = int(fixed_ts_utc.timestamp()) - 30
    return {
        "lemoncash": {
            "ask": 1790.0,
            "totalAsk": 1798.95,
            "bid": 1715.0,
            "totalBid": 1706.425,
            "time": ts,
        },
        "fiwind": {
            "ask": 1765.0,
            "totalAsk": 1765.0,
            "bid": 1745.0,
            "totalBid": 1745.0,
            "time": ts,
        },
        "huobip2p": {
            "ask": 0,
            "totalAsk": 0,
            "bid": 1330.0,
            "totalBid": 1330.0,
            "time": ts,
        },
        "weexp2p": {
            "ask": 1748.0,
            "totalAsk": 1748.0,
            "bid": 0,
            "totalBid": 0,
            "time": ts,
        },
        "binancep2p": {
            "ask": 1752.0,
            "totalAsk": 1752.0,
            "bid": 1742.0,
            "totalBid": 1742.0,
            "time": ts,
        },
    }


@pytest.fixture
def sample_criptoya_snapshot(
    fixed_ts_utc: datetime,
    sample_criptoya_raw: dict[str, Any],
) -> CriptoYaSnapshot:
    return CriptoYaSnapshot(
        fetched_at_utc=fixed_ts_utc,
        asset="USDT",
        fiat="ARS",
        volume=500.0,
        raw_quotes=sample_criptoya_raw,
        drift_reports=(),
    )
