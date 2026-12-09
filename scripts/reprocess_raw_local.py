"""Reprocess local raw JSON files into processed Parquet using the current schemas/transformers.

Demonstrates the core Data Lake benefit of keeping an immutable raw/ layer: when a parser
rule evolves (e.g., Binance P2P returning proMerchant as a JSON object instead of bool),
historical Parquet files can be deterministically regenerated without re-querying APIs.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from p2p_analytics.clients.binance_p2p import BinanceP2PSnapshot  # noqa: E402
from p2p_analytics.storage.local import LocalStorageBackend  # noqa: E402
from p2p_analytics.transform.orderbook import transform_binance_orderbook  # noqa: E402

FILENAME_PATTERN = re.compile(r"^binance_p2p_(\d{8}T\d{6}Z)_([a-zA-Z0-9]+)\.json$")


def reprocess_binance_raw(data_dir: Path) -> tuple[int, int, int]:
    """Regenerate processed p2p_orderbook Parquet files from raw Binance P2P JSONs."""
    raw_files = sorted((data_dir / "raw" / "source=binance_p2p").glob("**/*.json"))
    backend = LocalStorageBackend(base_dir=data_dir)

    reprocessed = 0
    total_rows = 0
    total_skipped = 0

    for raw_file in raw_files:
        match = FILENAME_PATTERN.match(raw_file.name)
        if not match:
            continue
        stamp_str, run_id = match.groups()
        ingestion_ts = datetime.strptime(stamp_str, "%Y%m%dT%H%M%SZ").replace(
            tzinfo=timezone.utc
        )

        doc = json.loads(raw_file.read_text(encoding="utf-8"))
        params = doc.get("request_params") or {}
        fetched_at = datetime.fromisoformat(doc["fetched_at_utc"]).astimezone(timezone.utc)

        snapshot = BinanceP2PSnapshot(
            fetched_at_utc=fetched_at,
            asset=params.get("asset", "USDT"),
            fiat=params.get("fiat", "ARS"),
            rows=int(params.get("rows", 10)),
            page=int(params.get("page", 1)),
            pay_types=tuple(params.get("payTypes") or ()),
            publisher_type=params.get("publisherType"),
            buy_raw=doc["sides"]["BUY"],
            sell_raw=doc["sides"]["SELL"],
            drift_reports=(),
        )

        table, summary = transform_binance_orderbook(
            snapshot,
            run_id=run_id,
            ingestion_ts_utc=ingestion_ts,
        )
        backend.write_processed_parquet(
            dataset="p2p_orderbook",
            table=table,
            ts_utc=ingestion_ts,
            run_id=run_id,
        )
        reprocessed += 1
        total_rows += summary.valid_rows
        total_skipped += summary.skipped_rows

    return reprocessed, total_rows, total_skipped


def main() -> None:
    data_dir = (PROJECT_ROOT / "data").resolve()
    files, rows, skipped = reprocess_binance_raw(data_dir)
    print(
        f"Reprocesados {files} archivo(s) de Binance P2P -> "
        f"{rows} filas validas | {skipped} filas salteadas."
    )


if __name__ == "__main__":
    main()
