"""Amazon S3 storage backend for Phase 2 AWS Lambda deployment (sa-east-1)."""

from __future__ import annotations

import gzip
import json
from datetime import datetime
from typing import Any

import boto3
import pyarrow as pa
import pyarrow.parquet as pq

from p2p_analytics.logging_utils import get_logger
from p2p_analytics.storage.base import (
    build_processed_relative_key,
    build_raw_relative_key,
)

logger = get_logger(__name__)


class S3StorageBackend:
    """Write raw JSON and Snappy-compressed Parquet directly to S3 in-memory via boto3."""

    def __init__(
        self,
        bucket_name: str,
        *,
        region_name: str = "sa-east-1",
        s3_client: Any | None = None,
    ) -> None:
        if not bucket_name:
            raise ValueError("S3_BUCKET_NAME must be set when STORAGE_BACKEND='s3'.")
        if region_name == "us-east-1":
            logger.warning(
                "AWS region is set to us-east-1; Binance P2P often blocks US IPs with HTTP 451. Prefer sa-east-1 or eu-central-1.",
                extra={"event": "region_warning", "aws_region": region_name},
            )
        self._bucket_name = bucket_name
        self._region_name = region_name
        self._s3 = s3_client or boto3.client("s3", region_name=region_name)

    def write_raw_json(
        self,
        *,
        source: str,
        payload: dict[str, Any],
        ts_utc: datetime,
        run_id: str,
    ) -> str:
        key = build_raw_relative_key(source, ts_utc, run_id, compressed=True)
        raw_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        body = gzip.compress(raw_bytes, compresslevel=6)
        self._s3.put_object(
            Bucket=self._bucket_name,
            Key=key,
            Body=body,
            ContentType="application/json",
            ContentEncoding="gzip",
        )
        uri = f"s3://{self._bucket_name}/{key}"
        logger.info(
            "Uploaded gzip-compressed raw JSON payload to S3.",
            extra={
                "event": "storage_raw_written",
                "backend": "s3",
                "source": source,
                "uri": uri,
                "raw_bytes": len(raw_bytes),
                "bytes": len(body),
            },
        )
        return uri

    def write_processed_parquet(
        self,
        *,
        dataset: str,
        table: pa.Table,
        ts_utc: datetime,
        run_id: str,
    ) -> str:
        key = build_processed_relative_key(dataset, ts_utc, run_id)
        sink = pa.BufferOutputStream()
        pq.write_table(
            table,
            sink,
            compression="snappy",
            use_dictionary=True,
        )
        body = sink.getvalue().to_pybytes()
        self._s3.put_object(
            Bucket=self._bucket_name,
            Key=key,
            Body=body,
            ContentType="application/vnd.apache.parquet",
        )
        uri = f"s3://{self._bucket_name}/{key}"
        logger.info(
            "Uploaded processed Parquet dataset to S3.",
            extra={
                "event": "storage_processed_written",
                "backend": "s3",
                "dataset": dataset,
                "uri": uri,
                "rows": table.num_rows,
                "bytes": len(body),
            },
        )
        return uri
