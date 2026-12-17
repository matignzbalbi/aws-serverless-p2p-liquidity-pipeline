"""Unit tests for dual local/S3 storage backends and end-to-end pipeline fault tolerance."""

from __future__ import annotations

import gzip
import json
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock

import pyarrow.parquet as pq

from p2p_analytics.clients.binance_p2p import BinanceP2PClient, BinanceP2PSnapshot
from p2p_analytics.clients.criptoya import CriptoYaClient, CriptoYaSnapshot
from p2p_analytics.clients.http import GeoBlockedError, UpstreamHttpError
from p2p_analytics.config import PipelineConfig
from p2p_analytics.pipeline import run_ingestion_pipeline
from p2p_analytics.schemas import (
    EXCHANGE_QUOTES_ARROW_SCHEMA,
    P2P_ORDERBOOK_ARROW_SCHEMA,
)
from p2p_analytics.storage.local import LocalStorageBackend
from p2p_analytics.storage.s3 import S3StorageBackend
from p2p_analytics.transform.orderbook import transform_binance_orderbook


def test_pipeline_writes_hive_partitioned_raw_json_and_parquet_locally(
    tmp_path: Path,
    fixed_ts_utc: datetime,
    sample_binance_snapshot: BinanceP2PSnapshot,
    sample_criptoya_snapshot: CriptoYaSnapshot,
) -> None:
    p2p_client = MagicMock(spec=BinanceP2PClient)
    p2p_client.fetch_orderbook.return_value = sample_binance_snapshot

    cy_client = MagicMock(spec=CriptoYaClient)
    cy_client.fetch_quotes.return_value = sample_criptoya_snapshot

    cfg = PipelineConfig(storage_backend="local", local_data_dir=tmp_path)
    result = run_ingestion_pipeline(
        config=cfg,
        binance_client=p2p_client,
        criptoya_client=cy_client,
        storage=LocalStorageBackend(base_dir=tmp_path),
        run_id="test001",
        now_utc=fixed_ts_utc,
    )

    assert result.status == "SUCCESS"
    assert result.errors == {}
    assert set(result.written_files.keys()) == {
        "raw_binance_p2p",
        "processed_p2p_orderbook",
        "raw_criptoya",
        "processed_exchange_quotes",
    }

    raw_p2p_path = Path(result.written_files["raw_binance_p2p"])
    assert "raw" in raw_p2p_path.parts
    assert "source=binance_p2p" in raw_p2p_path.parts
    assert "year=2026" in raw_p2p_path.parts
    assert "month=12" in raw_p2p_path.parts
    assert "day=07" in raw_p2p_path.parts
    assert json.loads(raw_p2p_path.read_text(encoding="utf-8"))["source"] == "binance_p2p"

    p2p_parquet = pq.read_table(result.written_files["processed_p2p_orderbook"])
    assert p2p_parquet.schema == P2P_ORDERBOOK_ARROW_SCHEMA
    assert p2p_parquet.num_rows == 4

    cy_parquet = pq.read_table(result.written_files["processed_exchange_quotes"])
    assert cy_parquet.schema == EXCHANGE_QUOTES_ARROW_SCHEMA
    assert cy_parquet.num_rows == 5


def test_pipeline_falls_back_to_criptoya_when_binance_is_blocked(
    tmp_path: Path,
    fixed_ts_utc: datetime,
    sample_criptoya_snapshot: CriptoYaSnapshot,
) -> None:
    p2p_client = MagicMock(spec=BinanceP2PClient)
    p2p_client.fetch_orderbook.side_effect = GeoBlockedError("HTTP 451 from us-east-1")

    cy_client = MagicMock(spec=CriptoYaClient)
    cy_client.fetch_quotes.return_value = sample_criptoya_snapshot

    cfg = PipelineConfig(storage_backend="local", local_data_dir=tmp_path)
    result = run_ingestion_pipeline(
        config=cfg,
        binance_client=p2p_client,
        criptoya_client=cy_client,
        storage=LocalStorageBackend(base_dir=tmp_path),
        run_id="fallback1",
        now_utc=fixed_ts_utc,
    )

    assert result.status == "PARTIAL_SUCCESS"
    assert "binance_p2p" in result.errors
    assert "raw_criptoya" in result.written_files
    assert "processed_exchange_quotes" in result.written_files
    assert result.binance_summary is None
    assert result.criptoya_summary is not None


def test_pipeline_reports_failed_when_both_sources_fail(
    tmp_path: Path,
    fixed_ts_utc: datetime,
) -> None:
    p2p_client = MagicMock(spec=BinanceP2PClient)
    p2p_client.fetch_orderbook.side_effect = UpstreamHttpError("Binance down")

    cy_client = MagicMock(spec=CriptoYaClient)
    cy_client.fetch_quotes.side_effect = UpstreamHttpError("CriptoYa down")

    cfg = PipelineConfig(storage_backend="local", local_data_dir=tmp_path)
    result = run_ingestion_pipeline(
        config=cfg,
        binance_client=p2p_client,
        criptoya_client=cy_client,
        storage=LocalStorageBackend(base_dir=tmp_path),
        run_id="fail001",
        now_utc=fixed_ts_utc,
    )

    assert result.status == "FAILED"
    assert set(result.errors.keys()) == {"binance_p2p", "criptoya"}
    assert result.written_files == {}


def test_s3_storage_backend_uploads_json_and_in_memory_parquet(
    fixed_ts_utc: datetime,
    sample_binance_snapshot: BinanceP2PSnapshot,
) -> None:
    mock_s3 = MagicMock()
    backend = S3StorageBackend(
        bucket_name="my-p2p-datalake-sa-east-1",
        region_name="sa-east-1",
        s3_client=mock_s3,
    )

    raw_uri = backend.write_raw_json(
        source="binance_p2p",
        payload=sample_binance_snapshot.to_raw_document(),
        ts_utc=fixed_ts_utc,
        run_id="s3run01",
    )
    table, _ = transform_binance_orderbook(
        sample_binance_snapshot, run_id="s3run01", ingestion_ts_utc=fixed_ts_utc
    )
    parquet_uri = backend.write_processed_parquet(
        dataset="p2p_orderbook",
        table=table,
        ts_utc=fixed_ts_utc,
        run_id="s3run01",
    )

    assert raw_uri == (
        "s3://my-p2p-datalake-sa-east-1/"
        "raw/source=binance_p2p/year=2026/month=12/day=07/"
        "binance_p2p_20261207T211500Z_s3run01.json.gz"
    )
    assert parquet_uri == (
        "s3://my-p2p-datalake-sa-east-1/"
        "processed/dataset=p2p_orderbook/year=2026/month=12/day=07/"
        "p2p_orderbook_20261207T211500Z_s3run01.parquet"
    )
    assert mock_s3.put_object.call_count == 2
    # Verify raw JSON is gzip-compressed
    raw_put_kwargs = mock_s3.put_object.call_args_list[0].kwargs
    assert raw_put_kwargs["ContentEncoding"] == "gzip"
    assert raw_put_kwargs["Body"][:2] == b"\x1f\x8b"
    assert json.loads(gzip.decompress(raw_put_kwargs["Body"]).decode("utf-8"))["source"] == "binance_p2p"
    # Verify uploaded Parquet bytes start with PAR1 magic header
    parquet_put_kwargs = mock_s3.put_object.call_args_list[1].kwargs
    assert parquet_put_kwargs["Body"][:4] == b"PAR1"
    assert parquet_put_kwargs["ContentType"] == "application/vnd.apache.parquet"
