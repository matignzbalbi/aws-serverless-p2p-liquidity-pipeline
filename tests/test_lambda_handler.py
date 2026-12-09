"""Unit tests for the AWS Lambda handler."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from p2p_analytics.lambda_handler import handler
from p2p_analytics.pipeline import PipelineRunResult


@pytest.mark.parametrize(
    ("run_status", "expected_code"),
    [
        ("SUCCESS", 200),
        ("PARTIAL_SUCCESS", 207),
        ("FAILED", 500),
    ],
)
def test_lambda_handler_maps_pipeline_status_to_http_code(
    monkeypatch: pytest.MonkeyPatch,
    run_status: str,
    expected_code: int,
) -> None:
    monkeypatch.setenv("STORAGE_BACKEND", "s3")
    monkeypatch.setenv("S3_BUCKET_NAME", "test-bucket")
    monkeypatch.setenv("AWS_REGION", "sa-east-1")

    fake_result = PipelineRunResult(
        run_id="lam001",
        ingestion_ts_utc="2026-12-08T21:00:00+00:00",
        status=run_status,  # type: ignore[arg-type]
        storage_backend="s3",
        written_files={"raw_binance_p2p": "s3://test-bucket/raw/example.json"},
    )
    fake_context = SimpleNamespace(aws_request_id="req-12345")

    with patch("p2p_analytics.lambda_handler.run_ingestion_pipeline", return_value=fake_result):
        response = handler({"source": "aws.events"}, fake_context)

    assert response["statusCode"] == expected_code
    assert response["body"]["run_id"] == "lam001"
    assert response["body"]["status"] == run_status
