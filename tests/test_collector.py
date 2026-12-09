"""Unit tests for atomic local writes, inter-side delay, and collector circuit breaker."""

from __future__ import annotations

import importlib.util
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock

import pyarrow.parquet as pq
import requests

from p2p_analytics.clients.binance_p2p import BinanceP2PClient, BinanceP2PSnapshot
from p2p_analytics.pipeline import PipelineRunResult
from p2p_analytics.storage.local import LocalStorageBackend
from p2p_analytics.transform.orderbook import transform_binance_orderbook


def _load_collector_module():
    script_path = Path(__file__).resolve().parents[1] / "scripts" / "run_local_collector.py"
    spec = importlib.util.spec_from_file_location("run_local_collector", script_path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_local_storage_writes_atomically_leaving_no_tmp_files(
    tmp_path: Path,
    fixed_ts_utc: datetime,
    sample_binance_snapshot: BinanceP2PSnapshot,
) -> None:
    backend = LocalStorageBackend(base_dir=tmp_path)
    raw_path = Path(
        backend.write_raw_json(
            source="binance_p2p",
            payload=sample_binance_snapshot.to_raw_document(),
            ts_utc=fixed_ts_utc,
            run_id="atom01",
        )
    )
    table, _ = transform_binance_orderbook(
        sample_binance_snapshot, run_id="atom01", ingestion_ts_utc=fixed_ts_utc
    )
    pq_path = Path(
        backend.write_processed_parquet(
            dataset="p2p_orderbook",
            table=table,
            ts_utc=fixed_ts_utc,
            run_id="atom01",
        )
    )

    assert raw_path.exists()
    assert pq_path.exists()
    assert list(tmp_path.rglob("*.tmp")) == []
    assert pq.read_table(pq_path).num_rows == 4


def test_binance_client_respects_inter_side_delay(
    sample_binance_buy_raw: dict,
    sample_binance_sell_raw: dict,
) -> None:
    session = MagicMock(spec=requests.Session)
    resp_buy = MagicMock(status_code=200, headers={}, text="")
    resp_buy.json.return_value = sample_binance_buy_raw
    resp_sell = MagicMock(status_code=200, headers={}, text="")
    resp_sell.json.return_value = sample_binance_sell_raw
    session.request.side_effect = [resp_buy, resp_sell]

    sleeps: list[float] = []
    client = BinanceP2PClient(session=session, sleep_fn=sleeps.append)
    client.fetch_orderbook(inter_side_delay_seconds=1.25)

    assert sleeps == [1.25]


def test_collector_circuit_breaker_triggers_on_451_429_and_consecutive_errors() -> None:
    collector = _load_collector_module()

    ok_res = PipelineRunResult("r1", "2026-12-07T00:00:00Z", "SUCCESS", "local")
    assert collector.should_trip_circuit_breaker(ok_res, 0, 3) is None

    geo_res = PipelineRunResult(
        "r2",
        "2026-12-07T00:00:00Z",
        "PARTIAL_SUCCESS",
        "local",
        errors={"binance_p2p": "GeoBlockedError: HTTP 451"},
    )
    assert "451" in (collector.should_trip_circuit_breaker(geo_res, 1, 3) or "")

    rl_res = PipelineRunResult(
        "r3",
        "2026-12-07T00:00:00Z",
        "PARTIAL_SUCCESS",
        "local",
        errors={"binance_p2p": "RateLimitError: HTTP 429"},
    )
    assert "429" in (collector.should_trip_circuit_breaker(rl_res, 1, 3) or "")

    generic_res = PipelineRunResult(
        "r4",
        "2026-12-07T00:00:00Z",
        "FAILED",
        "local",
        errors={"binance_p2p": "UpstreamHttpError: timeout"},
    )
    assert collector.should_trip_circuit_breaker(generic_res, 2, 3) is None
    assert "3 corridas" in (collector.should_trip_circuit_breaker(generic_res, 3, 3) or "")
