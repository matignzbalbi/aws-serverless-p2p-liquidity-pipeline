"""Local filesystem storage backend mirroring the S3 Data Lake partition layout."""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from p2p_analytics.logging_utils import get_logger
from p2p_analytics.storage.base import (
    build_processed_relative_key,
    build_raw_relative_key,
)

logger = get_logger(__name__)


class LocalStorageBackend:
    """Write raw JSON and Snappy-compressed Parquet files under a local base directory."""

    def __init__(self, base_dir: Path | str = Path("data")) -> None:
        self._base_dir = Path(base_dir)

    @property
    def base_dir(self) -> Path:
        return self._base_dir

    def write_raw_json(
        self,
        *,
        source: str,
        payload: dict[str, Any],
        ts_utc: datetime,
        run_id: str,
    ) -> str:
        rel_key = build_raw_relative_key(source, ts_utc, run_id)
        target = self._base_dir / rel_key
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp_target = target.with_suffix(target.suffix + ".tmp")
        try:
            tmp_target.write_text(
                json.dumps(payload, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            os.replace(tmp_target, target)
        except Exception:
            tmp_target.unlink(missing_ok=True)
            raise
        logger.info(
            "Saved raw JSON payload locally.",
            extra={
                "event": "storage_raw_written",
                "backend": "local",
                "source": source,
                "path": str(target),
                "bytes": target.stat().st_size,
            },
        )
        return str(target)

    def write_processed_parquet(
        self,
        *,
        dataset: str,
        table: pa.Table,
        ts_utc: datetime,
        run_id: str,
    ) -> str:
        rel_key = build_processed_relative_key(dataset, ts_utc, run_id)
        target = self._base_dir / rel_key
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp_target = target.with_suffix(target.suffix + ".tmp")
        try:
            pq.write_table(
                table,
                tmp_target,
                compression="snappy",
                use_dictionary=True,
            )
            os.replace(tmp_target, target)
        except Exception:
            tmp_target.unlink(missing_ok=True)
            raise
        logger.info(
            "Saved processed Parquet dataset locally.",
            extra={
                "event": "storage_processed_written",
                "backend": "local",
                "dataset": dataset,
                "path": str(target),
                "rows": table.num_rows,
                "bytes": target.stat().st_size,
            },
        )
        return str(target)
