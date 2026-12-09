"""AWS Lambda entrypoint reusing the Phase 1 ingestion pipeline."""

from __future__ import annotations

from typing import Any

from p2p_analytics.config import PipelineConfig
from p2p_analytics.logging_utils import configure_logging, get_logger
from p2p_analytics.pipeline import run_ingestion_pipeline

logger = get_logger(__name__)


def handler(event: dict[str, Any] | None, context: Any = None) -> dict[str, Any]:
    """AWS Lambda handler invoked manually (Stage 2) or by EventBridge (Stage 4)."""
    cfg = PipelineConfig.from_env()
    configure_logging(cfg.log_level)

    request_id = getattr(context, "aws_request_id", None)
    logger.info(
        "AWS Lambda invocation started.",
        extra={
            "event": "lambda_invocation_started",
            "aws_request_id": request_id,
            "aws_region": cfg.aws_region,
            "storage_backend": cfg.storage_backend,
            "trigger_source": (event or {}).get("source", "manual"),
        },
    )

    result = run_ingestion_pipeline(config=cfg)

    status_code_map = {
        "SUCCESS": 200,
        "PARTIAL_SUCCESS": 207,
        "FAILED": 500,
    }
    status_code = status_code_map.get(result.status, 500)

    logger.info(
        "AWS Lambda invocation finished.",
        extra={
            "event": "lambda_invocation_finished",
            "aws_request_id": request_id,
            "run_id": result.run_id,
            "status": result.status,
            "status_code": status_code,
        },
    )

    return {
        "statusCode": status_code,
        "body": result.to_dict(),
    }
