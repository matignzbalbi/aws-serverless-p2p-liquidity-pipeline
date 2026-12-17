"""Unit tests for HTTP resilience, Binance P2P client, CriptoYa client, and schema drift detection."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest
import requests

from p2p_analytics.clients.binance_p2p import BinanceP2PClient
from p2p_analytics.clients.criptoya import CriptoYaClient
from p2p_analytics.clients.http import (
    ApiClientError,
    GeoBlockedError,
    RateLimitError,
    request_json_with_retry,
)


def _mock_response(
    status_code: int = 200,
    json_data: Any = None,
    headers: dict[str, str] | None = None,
    text: str = "",
) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.headers = headers or {}
    resp.text = text
    if isinstance(json_data, Exception):
        resp.json.side_effect = json_data
    else:
        resp.json.return_value = json_data
    return resp


def test_http_retries_on_503_then_succeeds() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.side_effect = [
        _mock_response(status_code=503, text="Service Unavailable"),
        _mock_response(status_code=200, json_data={"ok": True}),
    ]
    sleeps: list[float] = []

    body = request_json_with_retry(
        session,
        "GET",
        "https://example.test/api",
        source="test",
        max_retries=2,
        backoff_factor=0.5,
        sleep_fn=sleeps.append,
    )

    assert body == {"ok": True}
    assert sleeps == [0.5]
    assert session.request.call_count == 2


def test_http_geo_blocked_451_fails_immediately_without_retries() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _mock_response(status_code=451, text="Restricted location")
    sleeps: list[float] = []

    with pytest.raises(GeoBlockedError):
        request_json_with_retry(
            session,
            "POST",
            "https://p2p.binance.com/test",
            source="binance_p2p:BUY",
            max_retries=3,
            sleep_fn=sleeps.append,
        )

    assert sleeps == []
    assert session.request.call_count == 1


def test_http_rate_limit_429_exhausts_retries() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _mock_response(
        status_code=429, headers={"Retry-After": "1"}
    )
    sleeps: list[float] = []

    with pytest.raises(RateLimitError):
        request_json_with_retry(
            session,
            "GET",
            "https://example.test/api",
            source="criptoya",
            max_retries=2,
            sleep_fn=sleeps.append,
        )

    assert sleeps == [1.0, 1.0]
    assert session.request.call_count == 3


def test_binance_client_fetches_buy_and_sell_and_detects_schema_drift(
    sample_binance_buy_raw: dict[str, Any],
    sample_binance_sell_raw: dict[str, Any],
) -> None:
    # Remove an expected optional key to verify drift detection does not crash the client.
    buy_with_drift = {
        **sample_binance_buy_raw,
        "data": [
            {
                **sample_binance_buy_raw["data"][0],
                "adv": {
                    k: v
                    for k, v in sample_binance_buy_raw["data"][0]["adv"].items()
                    if k != "payTimeLimit"
                },
            }
        ],
    }

    session = MagicMock(spec=requests.Session)
    session.request.side_effect = [
        _mock_response(status_code=200, json_data=buy_with_drift),
        _mock_response(status_code=200, json_data=sample_binance_sell_raw),
    ]

    client = BinanceP2PClient(session=session, sleep_fn=lambda _: None)
    snapshot = client.fetch_orderbook(asset="USDT", fiat="ARS", rows=10, publisher_type="merchant")

    assert snapshot.asset == "USDT"
    assert snapshot.fiat == "ARS"
    assert len(snapshot.buy_raw["data"]) == 1
    assert len(snapshot.sell_raw["data"]) == 2
    assert any(
        "payTimeLimit" in report.missing_expected_keys for report in snapshot.drift_reports
    )


def test_binance_client_raises_on_api_error_code() -> None:
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _mock_response(
        status_code=200,
        json_data={"code": "999999", "message": "Blocked", "success": False, "data": []},
    )
    client = BinanceP2PClient(session=session, sleep_fn=lambda _: None)

    with pytest.raises(ApiClientError):
        client.fetch_side(trade_type="BUY")


def test_criptoya_client_fetches_quotes(sample_criptoya_raw: dict[str, Any]) -> None:
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _mock_response(status_code=200, json_data=sample_criptoya_raw)

    client = CriptoYaClient(session=session, sleep_fn=lambda _: None)
    snapshot = client.fetch_quotes(asset="USDT", fiat="ARS", volume=500.0)

    assert snapshot.volume == 500.0
    assert "lemoncash" in snapshot.raw_quotes
    assert snapshot.drift_reports == ()
    called_url = session.request.call_args.kwargs["url"]
    assert called_url.endswith("/USDT/ARS/500")


def test_binance_client_paginates_multiple_pages_and_deduplicates_shifted_ads(
    sample_binance_buy_raw: dict[str, Any],
    sample_binance_sell_raw: dict[str, Any],
) -> None:
    """Fetching 3 pages sends publisherType=None (all advertisers) and deduplicates overlapping advNo."""
    item_a = sample_binance_buy_raw["data"][0]  # advNo 1001
    item_b = sample_binance_buy_raw["data"][1]  # advNo 1002
    item_c = {**item_b, "adv": {**item_b["adv"], "advNo": "1003", "price": "1753.00"}}
    item_d = {**item_b, "adv": {**item_b["adv"], "advNo": "1004", "price": "1754.00"}}

    buy_p1 = {**sample_binance_buy_raw, "data": [item_a, item_b]}
    buy_p2 = {**sample_binance_buy_raw, "data": [item_b, item_c]}  # 1002 shifted from page 1 -> page 2
    buy_p3 = {**sample_binance_buy_raw, "data": [item_d]}  # < rows (2), stops cleanly

    sell_p1 = {**sample_binance_sell_raw, "data": [sample_binance_sell_raw["data"][0]]}  # < rows (2)

    session = MagicMock(spec=requests.Session)
    session.request.side_effect = [
        _mock_response(status_code=200, json_data=buy_p1),
        _mock_response(status_code=200, json_data=buy_p2),
        _mock_response(status_code=200, json_data=buy_p3),
        _mock_response(status_code=200, json_data=sell_p1),
    ]

    sleeps: list[float] = []
    client = BinanceP2PClient(session=session, sleep_fn=sleeps.append)
    snap = client.fetch_orderbook(
        rows=2,
        pages=3,
        publisher_type=None,
        inter_side_delay_seconds=0.3,
    )

    assert snap.publisher_type is None
    assert snap.pages == 3
    assert [it["adv"]["advNo"] for it in snap.buy_raw["data"]] == ["1001", "1002", "1003", "1004"]
    assert snap.buy_raw["pages_fetched"] == 3
    assert len(snap.sell_raw["data"]) == 1
    # Verify payload sent publisherType=None (both merchants and non-merchants)
    first_payload = session.request.call_args_list[0].kwargs["json"]
    assert first_payload["publisherType"] is None
    assert first_payload["page"] == 1
    assert sleeps == [0.3, 0.3, 0.3]


def test_binance_client_formats_trans_amount_filter(
    sample_binance_buy_raw: dict[str, Any],
) -> None:
    session = MagicMock(spec=requests.Session)
    session.request.return_value = _mock_response(status_code=200, json_data=sample_binance_buy_raw)
    client = BinanceP2PClient(session=session, sleep_fn=lambda _: None)

    client.fetch_side(trade_type="BUY", trans_amount=30000.0)
    assert session.request.call_args.kwargs["json"]["transAmount"] == "30000"

    client.fetch_side(trade_type="BUY", trans_amount=1500.5)
    assert session.request.call_args.kwargs["json"]["transAmount"] == "1500.5"

    client.fetch_side(trade_type="BUY", trans_amount=None)
    assert "transAmount" not in session.request.call_args.kwargs["json"]

    client.fetch_side(trade_type="BUY", trans_amount=0.0)
    assert "transAmount" not in session.request.call_args.kwargs["json"]
