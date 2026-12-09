"""Typed configuration loaded from environment variables with safe defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

StorageBackendType = Literal["local", "s3"]


def _parse_csv_tuple(raw: str | None) -> tuple[str, ...]:
    if not raw:
        return ()
    return tuple(item.strip() for item in raw.split(",") if item.strip())


def _parse_optional_str(raw: str | None) -> str | None:
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned or cleaned.lower() in {"none", "null", "all"}:
        return None
    return cleaned


@dataclass(frozen=True)
class PipelineConfig:
    """Runtime settings for both local development (Phase 1) and AWS Lambda (Phase 2)."""

    storage_backend: StorageBackendType = "local"
    local_data_dir: Path = Path("data")
    aws_region: str = "sa-east-1"
    s3_bucket_name: str | None = None

    asset: str = "USDT"
    fiat: str = "ARS"
    binance_p2p_rows: int = 20
    binance_p2p_page: int = 1
    binance_p2p_pages: int = 5
    binance_p2p_pay_types: tuple[str, ...] = ()
    binance_p2p_publisher_type: str | None = None
    criptoya_volume: float = 500.0

    http_timeout_seconds: float = 12.0
    http_max_retries: int = 3
    http_backoff_factor: float = 0.8
    binance_inter_side_delay_seconds: float = 0.0
    log_level: str = "INFO"

    @classmethod
    def from_env(cls) -> PipelineConfig:
        """Build configuration from environment variables."""
        backend_raw = os.getenv("STORAGE_BACKEND", "local").strip().lower()
        if backend_raw not in {"local", "s3"}:
            raise ValueError(
                f"Invalid STORAGE_BACKEND='{backend_raw}'. Expected 'local' or 's3'."
            )

        publisher_env = os.getenv("BINANCE_P2P_PUBLISHER_TYPE")
        publisher_type = _parse_optional_str(publisher_env)

        return cls(
            storage_backend=backend_raw,  # type: ignore[arg-type]
            local_data_dir=Path(os.getenv("LOCAL_DATA_DIR", "data")),
            aws_region=os.getenv("AWS_REGION", "sa-east-1").strip(),
            s3_bucket_name=_parse_optional_str(os.getenv("S3_BUCKET_NAME")),
            asset=os.getenv("ASSET", "USDT").strip().upper(),
            fiat=os.getenv("FIAT", "ARS").strip().upper(),
            binance_p2p_rows=int(os.getenv("BINANCE_P2P_ROWS", "20")),
            binance_p2p_page=int(os.getenv("BINANCE_P2P_PAGE", "1")),
            binance_p2p_pages=max(1, int(os.getenv("BINANCE_P2P_PAGES", "5"))),
            binance_p2p_pay_types=_parse_csv_tuple(os.getenv("BINANCE_P2P_PAY_TYPES")),
            binance_p2p_publisher_type=publisher_type,
            criptoya_volume=float(os.getenv("CRIPTOYA_VOLUME", "500")),
            http_timeout_seconds=float(os.getenv("HTTP_TIMEOUT_SECONDS", "12")),
            http_max_retries=int(os.getenv("HTTP_MAX_RETRIES", "3")),
            http_backoff_factor=float(os.getenv("HTTP_BACKOFF_FACTOR", "0.8")),
            binance_inter_side_delay_seconds=float(
                os.getenv("BINANCE_INTER_SIDE_DELAY_SECONDS", "0")
            ),
            log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper(),
        )
