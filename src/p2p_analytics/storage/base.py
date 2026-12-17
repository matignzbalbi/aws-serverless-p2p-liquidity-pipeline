"""Storage backend interface and Hive-partitioned key builders."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Protocol

import pyarrow as pa


def _utc_partition_parts(ts_utc: datetime) -> tuple[str, str, str, str]:
    utc_dt = ts_utc.astimezone(timezone.utc)
    return (
        f"{utc_dt.year:04d}",
        f"{utc_dt.month:02d}",
        f"{utc_dt.day:02d}",
        utc_dt.strftime("%Y%m%dT%H%M%SZ"),
    )


def build_raw_relative_key(
    source: str,
    ts_utc: datetime,
    run_id: str,
    *,
    compressed: bool = False,
) -> str:
    """Build Hive-partitioned key for the raw JSON Data Lake layer."""
    year, month, day, stamp = _utc_partition_parts(ts_utc)
    ext = "json.gz" if compressed else "json"
    return (
        f"raw/source={source}/year={year}/month={month}/day={day}/"
        f"{source}_{stamp}_{run_id}.{ext}"
    )


def build_processed_relative_key(dataset: str, ts_utc: datetime, run_id: str) -> str:
    """Build Hive-partitioned key for the processed Parquet Data Lake layer."""
    year, month, day, stamp = _utc_partition_parts(ts_utc)
    return (
        f"processed/dataset={dataset}/year={year}/month={month}/day={day}/"
        f"{dataset}_{stamp}_{run_id}.parquet"
    )


class StorageBackend(Protocol):
    """Interchangeable storage contract ('local' in Phase 1, 's3' in Phase 2)."""

    def write_raw_json(
        self,
        *,
        source: str,
        payload: dict[str, Any],
        ts_utc: datetime,
        run_id: str,
    ) -> str: ...

    def write_processed_parquet(
        self,
        *,
        dataset: str,
        table: pa.Table,
        ts_utc: datetime,
        run_id: str,
    ) -> str: ...
