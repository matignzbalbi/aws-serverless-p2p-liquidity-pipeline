"""Build a Linux x86_64 (Python 3.12) deployment zip for AWS Lambda from Windows/Linux.

boto3 is preinstalled in the AWS Lambda Python 3.12 runtime, and pyarrow is provided
by the official AWS managed layer (AWSSDKPandas-Python312), so this zip bundles only
our lightweight package + Linux wheels for requests and pydantic (~5-7 MB total).
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BUILD_DIR = PROJECT_ROOT / "build"
STAGE_DIR = BUILD_DIR / "lambda_package"
ZIP_PATH = BUILD_DIR / "lambda_function.zip"
SRC_PACKAGE_DIR = PROJECT_ROOT / "src" / "p2p_analytics"

LAMBDA_PIP_PACKAGES = ["requests>=2.32.0", "pydantic>=2.9.0"]


def build_lambda_zip() -> Path:
    if STAGE_DIR.exists():
        shutil.rmtree(STAGE_DIR)
    STAGE_DIR.mkdir(parents=True, exist_ok=True)

    pip_cmd = [
        sys.executable,
        "-m",
        "pip",
        "install",
        "--platform",
        "manylinux2014_x86_64",
        "--implementation",
        "cp",
        "--python-version",
        "3.12",
        "--only-binary=:all:",
        "--upgrade",
        "--target",
        str(STAGE_DIR),
        *LAMBDA_PIP_PACKAGES,
    ]
    print("Installing Linux x86_64 (Python 3.12) wheels for AWS Lambda...")
    subprocess.run(pip_cmd, check=True)

    # Copy our application package
    shutil.copytree(
        SRC_PACKAGE_DIR,
        STAGE_DIR / "p2p_analytics",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
    )

    # Remove any __pycache__ folders inside installed wheels
    for cache_dir in STAGE_DIR.rglob("__pycache__"):
        shutil.rmtree(cache_dir, ignore_errors=True)

    # Create zip with POSIX forward slashes and standard readable permissions
    if ZIP_PATH.exists():
        ZIP_PATH.unlink()
    ZIP_PATH.parent.mkdir(parents=True, exist_ok=True)

    file_count = 0
    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for file_path in sorted(STAGE_DIR.rglob("*")):
            if file_path.is_file():
                arcname = file_path.relative_to(STAGE_DIR).as_posix()
                info = zipfile.ZipInfo(arcname)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                zf.writestr(info, file_path.read_bytes())
                file_count += 1

    size_mb = ZIP_PATH.stat().st_size / (1024 * 1024)
    print(f"Built AWS Lambda package: {ZIP_PATH} ({size_mb:.2f} MB, {file_count} files)")
    return ZIP_PATH


if __name__ == "__main__":
    build_lambda_zip()
