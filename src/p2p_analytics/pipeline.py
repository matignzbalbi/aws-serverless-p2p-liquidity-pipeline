"""End-to-end ingestion orchestrator shared by local scripts (Phase 1) and AWS Lambda (Phase 2)."""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

from p2p_analytics.clients.binance_p2p import BinanceP2PClient, BinanceP2PSnapshot
from p2p_analytics.clients.criptoya import CriptoYaClient, CriptoYaSnapshot
from p2p_analytics.clients.http import build_http_session
from p2p_analytics.config import PipelineConfig
from p2p_analytics.logging_utils import configure_logging, get_logger
from p2p_analytics.storage import StorageBackend, create_storage_backend
from p2p_analytics.transform.orderbook import OrderbookSummary, transform_binance_orderbook
from p2p_analytics.transform.quotes import QuotesSummary, transform_criptoya_quotes

logger = get_logger(__name__)

RunStatus = Literal["SUCCESS", "PARTIAL_SUCCESS", "FAILED"]


@dataclass
class PipelineRunResult:
    """Structured execution report returned by each pipeline run."""

    run_id: str
    ingestion_ts_utc: str
    status: RunStatus
    storage_backend: str
    written_files: dict[str, str] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    binance_summary: OrderbookSummary | None = None
    criptoya_summary: QuotesSummary | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def run_ingestion_pipeline(
    config: PipelineConfig | None = None,
    *,
    binance_client: BinanceP2PClient | None = None,
    criptoya_client: CriptoYaClient | None = None,
    storage: StorageBackend | None = None,
    run_id: str | None = None,
    now_utc: datetime | None = None,
) -> PipelineRunResult:
    """Run one complete extraction, validation, transformation, and dual-layer write cycle.

    Sources are isolated so a transient Binance P2P block/rate-limit does not prevent
    CriptoYa fallback data from being persisted (and vice versa).
    """
    cfg = config or PipelineConfig.from_env()
    configure_logging(cfg.log_level)

    actual_run_id = run_id or uuid.uuid4().hex[:12]
    ingestion_ts = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    backend = storage or create_storage_backend(cfg)

    shared_session = None
    if binance_client is None or criptoya_client is None:
        shared_session = build_http_session()

    p2p_client = binance_client or BinanceP2PClient(
        session=shared_session,
        timeout_seconds=cfg.http_timeout_seconds,
        max_retries=cfg.http_max_retries,
        backoff_factor=cfg.http_backoff_factor,
    )
    cy_client = criptoya_client or CriptoYaClient(
        session=shared_session,
        timeout_seconds=cfg.http_timeout_seconds,
        max_retries=cfg.http_max_retries,
        backoff_factor=cfg.http_backoff_factor,
    )

    written_files: dict[str, str] = {}
    errors: dict[str, str] = {}
    binance_summary: OrderbookSummary | None = None
    criptoya_summary: QuotesSummary | None = None

    logger.info(
        "Starting P2P liquidity & spread ingestion run.",
        extra={
            "event": "pipeline_run_started",
            "run_id": actual_run_id,
            "asset": cfg.asset,
            "fiat": cfg.fiat,
            "storage_backend": cfg.storage_backend,
            "publisher_type": cfg.binance_p2p_publisher_type or "all",
        },
    )

    # 1. Binance P2P (primary orderbook depth source)
    p2p_snapshot: BinanceP2PSnapshot | None = None
    try:
        fetch_kwargs: dict[str, Any] = {
            "asset": cfg.asset,
            "fiat": cfg.fiat,
            "rows": cfg.binance_p2p_rows,
            "page": cfg.binance_p2p_page,
            "pages": cfg.binance_p2p_pages,
            "pay_types": cfg.binance_p2p_pay_types,
            "publisher_type": cfg.binance_p2p_publisher_type,
        }
        if cfg.binance_inter_side_delay_seconds > 0:
            fetch_kwargs["inter_side_delay_seconds"] = (
                cfg.binance_inter_side_delay_seconds
            )
        p2p_snapshot = p2p_client.fetch_orderbook(**fetch_kwargs)
        written_files["raw_binance_p2p"] = backend.write_raw_json(
            source="binance_p2p",
            payload=p2p_snapshot.to_raw_document(),
            ts_utc=ingestion_ts,
            run_id=actual_run_id,
        )
        p2p_table, binance_summary = transform_binance_orderbook(
            p2p_snapshot,
            run_id=actual_run_id,
            ingestion_ts_utc=ingestion_ts,
        )
        written_files["processed_p2p_orderbook"] = backend.write_processed_parquet(
            dataset="p2p_orderbook",
            table=p2p_table,
            ts_utc=ingestion_ts,
            run_id=actual_run_id,
        )
    except Exception as exc:
        errors["binance_p2p"] = f"{type(exc).__name__}: {exc}"
        logger.error(
            "Binance P2P ingestion failed; continuing with CriptoYa fallback.",
            extra={
                "event": "source_ingestion_failed",
                "run_id": actual_run_id,
                "source": "binance_p2p",
                "error_type": type(exc).__name__,
                "error": str(exc),
            },
        )

    # 2. CriptoYa (local exchanges benchmark & fallback source)
    cy_snapshot: CriptoYaSnapshot | None = None
    try:
        cy_snapshot = cy_client.fetch_quotes(
            asset=cfg.asset,
            fiat=cfg.fiat,
            volume=cfg.criptoya_volume,
        )
        written_files["raw_criptoya"] = backend.write_raw_json(
            source="criptoya",
            payload=cy_snapshot.to_raw_document(),
            ts_utc=ingestion_ts,
            run_id=actual_run_id,
        )
        cy_table, criptoya_summary = transform_criptoya_quotes(
            cy_snapshot,
            run_id=actual_run_id,
            ingestion_ts_utc=ingestion_ts,
            binance_p2p_ref_ask=binance_summary.best_ask if binance_summary else None,
            binance_p2p_ref_bid=binance_summary.best_bid if binance_summary else None,
        )
        written_files["processed_exchange_quotes"] = backend.write_processed_parquet(
            dataset="exchange_quotes",
            table=cy_table,
            ts_utc=ingestion_ts,
            run_id=actual_run_id,
        )
    except Exception as exc:
        errors["criptoya"] = f"{type(exc).__name__}: {exc}"
        logger.error(
            "CriptoYa ingestion failed.",
            extra={
                "event": "source_ingestion_failed",
                "run_id": actual_run_id,
                "source": "criptoya",
                "error_type": type(exc).__name__,
                "error": str(exc),
            },
        )

    if not errors:
        status: RunStatus = "SUCCESS"
    elif len(errors) < 2:
        status = "PARTIAL_SUCCESS"
    else:
        status = "FAILED"

    result = PipelineRunResult(
        run_id=actual_run_id,
        ingestion_ts_utc=ingestion_ts.isoformat(),
        status=status,
        storage_backend=cfg.storage_backend,
        written_files=written_files,
        errors=errors,
        binance_summary=binance_summary,
        criptoya_summary=criptoya_summary,
    )

    logger.info(
        "Completed P2P liquidity & spread ingestion run.",
        extra={
            "event": "pipeline_run_completed",
            "run_id": actual_run_id,
            "status": status,
            "written_count": len(written_files),
            "error_count": len(errors),
        },
    )
    return result


def main() -> None:
    """CLI entrypoint printing the JSON run summary to stdout."""
    result = run_ingestion_pipeline()
    print(json.dumps(result.to_dict(), indent=2, ensure_ascii=False))
    if result.status == "FAILED":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
