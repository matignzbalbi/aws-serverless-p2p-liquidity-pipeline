"""Interchangeable storage backends (local filesystem for Phase 1, Amazon S3 for Phase 2)."""

from p2p_analytics.config import PipelineConfig
from p2p_analytics.storage.base import (
    StorageBackend,
    build_processed_relative_key,
    build_raw_relative_key,
)
from p2p_analytics.storage.local import LocalStorageBackend
from p2p_analytics.storage.s3 import S3StorageBackend


def create_storage_backend(config: PipelineConfig) -> StorageBackend:
    """Instantiate the configured storage backend ('local' or 's3')."""
    if config.storage_backend == "local":
        return LocalStorageBackend(base_dir=config.local_data_dir)
    if config.storage_backend == "s3":
        return S3StorageBackend(
            bucket_name=config.s3_bucket_name or "",
            region_name=config.aws_region,
        )
    raise ValueError(f"Unsupported storage backend: {config.storage_backend}")


__all__ = [
    "LocalStorageBackend",
    "S3StorageBackend",
    "StorageBackend",
    "build_processed_relative_key",
    "build_raw_relative_key",
    "create_storage_backend",
]
