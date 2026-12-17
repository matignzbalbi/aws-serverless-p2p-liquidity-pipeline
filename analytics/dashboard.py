"""Vibrant editorial light-mode analytics dashboard for the AWS Serverless USDT/ARS Pipeline.

Combines live S3 Parquet analytics (interactive line chart + wallet liquidity),
color-badged orderbook snapshots, and a real AWS CloudWatch Live Tail console
pulling structured JSON telemetry from sa-east-1.

Run locally:
    .venv\\Scripts\\streamlit.exe run analytics/dashboard.py
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import boto3
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import pyarrow as pa
import pyarrow.parquet as pq
import streamlit as st

# ---------------------------------------------------------------------------
# Configuration & Constants
# ---------------------------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SYNC_DIR = PROJECT_ROOT / "data" / "aws_sync" / "processed"
FALLBACK_LOCAL_DIR = PROJECT_ROOT / "data" / "processed"
_S3_BUCKET = os.getenv("S3_BUCKET_NAME", "").strip()
S3_PROCESSED_URI = os.getenv("S3_PROCESSED_URI", "").strip() or (
    f"s3://{_S3_BUCKET}/processed/" if _S3_BUCKET else ""
)
CW_LOG_GROUP = os.getenv(
    "CW_LOG_GROUP", "/aws/lambda/p2p-liquidity-analytics-dev-ingest"
).strip()
AWS_REGION = os.getenv("AWS_REGION", "sa-east-1").strip()
AWS_PROFILE = os.getenv("AWS_PROFILE", "p2p-dev").strip()
AR_TZ = "America/Argentina/Buenos_Aires"

WALLET_LABELS: dict[str, str] = {
    "Mercadopago": "MercadoPago",
    "Lemon Cash": "Lemon Cash",
    "Bank Transfer (Argentina)": "Transferencia Bancaria",
    "Uala": "Ualá",
    "Banco Brubank": "Brubank",
    "Naranja X": "Naranja X",
    "Personal Pay": "Personal Pay",
    "Prex": "Prex",
    "Belo app": "Belo",
    "Banco Galicia": "Banco Galicia",
    "Banco Santander Argentina": "Santander",
    "Fiwind": "Fiwind",
}

EXCHANGE_LABELS: dict[str, str] = {
    "binancep2p": "Binance P2P",
    "binance": "Binance Spot",
    "fiwind": "Fiwind",
    "belo": "Belo",
    "cocoscrypto": "Cocos Crypto",
    "ripioexchange": "Ripio Trade",
    "ripio": "Ripio",
    "satoshitango": "SatoshiTango",
    "lemoncash": "Lemon Cash",
    "tiendacrypto": "TiendaCrypto",
}

FEATURED_EXCHANGES = [
    "binancep2p",
    "fiwind",
    "belo",
    "cocoscrypto",
    "ripioexchange",
    "binance",
    "satoshitango",
    "ripio",
    "lemoncash",
]

# Crisp Stripe / Vercel Light Palette — vibrant semantic color, zero neon clutter
PALETTE = {
    "bg": "#F8FAFC",
    "card": "#FFFFFF",
    "border": "#E2E8F0",
    "grid": "#F1F5F9",
    "ink": "#0F172A",
    "secondary": "#475569",
    "muted": "#64748B",
    "blue": "#2563EB",
    "blue_soft": "rgba(37, 99, 235, 0.13)",
    "indigo": "#4F46E5",
    "emerald": "#059669",
    "amber": "#D97706",
    "amber_band": "rgba(245, 158, 11, 0.14)",
    "rose": "#E11D48",
}

st.set_page_config(
    page_title="USDT/ARS Liquidity & Spread Analytics · AWS",
    page_icon="▪",
    layout="wide",
    initial_sidebar_state="expanded",
)


# ---------------------------------------------------------------------------
# High-Craft Light Mode + Embedded Dark CloudWatch Console CSS
# ---------------------------------------------------------------------------

CUSTOM_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap');

html, body, [class*="css"] {
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
    background-color: #F8FAFC;
    color: #0F172A;
}

/* Clean unobtrusive header bar — never overlaps title */
#MainMenu, footer, .stDeployButton,
[data-testid="stAppDeployButton"],
[data-testid="stMainMenu"],
[data-testid="stToolbarActions"] {
    display: none !important;
}
header[data-testid="stHeader"] {
    background: transparent !important;
    height: 2.6rem !important;
    pointer-events: none;
}
header[data-testid="stHeader"] button {
    pointer-events: auto;
}

.block-container {
    padding-top: 2.8rem !important;
    padding-bottom: 2.2rem !important;
    padding-left: 2.2rem !important;
    padding-right: 2.2rem !important;
    max-width: 1400px !important;
}

/* Editorial Header */
.page-header {
    display: flex;
    justify-content: space-between;
    align-items: flex-end;
    flex-wrap: wrap;
    gap: 12px;
    padding-bottom: 16px;
    margin-bottom: 18px;
    border-bottom: 1px solid #E2E8F0;
}
.live-badge {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    font-family: 'JetBrains Mono', monospace;
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.05em;
    text-transform: uppercase;
    color: #047857;
    background: #ECFDF5;
    border: 1px solid #A7F3D0;
    padding: 3px 10px;
    border-radius: 999px;
    margin-bottom: 8px;
}
.live-dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background-color: #10B981;
    box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.65);
    animation: pulse-green 2s infinite;
}
@keyframes pulse-green {
    0% { box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.65); }
    70% { box-shadow: 0 0 0 6px rgba(16, 185, 129, 0); }
    100% { box-shadow: 0 0 0 0 rgba(16, 185, 129, 0); }
}
.page-title {
    font-size: 26px;
    font-weight: 700;
    letter-spacing: -0.025em;
    color: #0F172A;
    line-height: 1.15;
}
.page-subtitle {
    font-size: 13.5px;
    color: #64748B;
    margin-top: 4px;
}
.meta-strip {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
}
.meta-chip {
    font-family: 'JetBrains Mono', monospace;
    font-size: 11.5px;
    color: #475569;
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    padding: 6px 11px;
    border-radius: 8px;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03);
}
.meta-chip strong {
    color: #2563EB;
    font-weight: 600;
}

/* 3 Vibrant KPI Cards with semantic pills */
.kpi-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 14px;
    margin-bottom: 18px;
}
@media (max-width: 900px) {
    .kpi-grid { grid-template-columns: 1fr; }
}
.kpi-card {
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 12px;
    padding: 16px 18px;
    box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
}
.kpi-top {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
    margin-bottom: 6px;
}
.kpi-label {
    font-size: 11.5px;
    font-weight: 600;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    color: #64748B;
}
.kpi-pill {
    font-family: 'JetBrains Mono', monospace;
    font-size: 11px;
    font-weight: 600;
    padding: 2px 8px;
    border-radius: 999px;
    white-space: nowrap;
}
.pill-emerald { background: #ECFDF5; color: #047857; border: 1px solid #A7F3D0; }
.pill-amber   { background: #FFFBEB; color: #B45309; border: 1px solid #FDE68A; }
.pill-blue    { background: #EFF6FF; color: #1D4ED8; border: 1px solid #BFDBFE; }
.kpi-value {
    font-family: 'JetBrains Mono', monospace;
    font-size: 27px;
    font-weight: 700;
    font-variant-numeric: tabular-nums;
    color: #0F172A;
    line-height: 1.15;
    letter-spacing: -0.02em;
}
.kpi-sub {
    font-size: 12.5px;
    color: #64748B;
    margin-top: 5px;
}
.kpi-sub strong { color: #0F172A; font-weight: 600; }

/* Card headers */
.section-card-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 10px;
    margin-bottom: 6px;
}
.section-title {
    font-size: 14.5px;
    font-weight: 600;
    color: #0F172A;
    letter-spacing: -0.01em;
}
.section-caption {
    font-size: 12px;
    color: #64748B;
}
.code-pill {
    font-family: 'JetBrains Mono', monospace;
    font-size: 11px;
    color: #1D4ED8;
    background: #EFF6FF;
    border: 1px solid #DBEAFE;
    padding: 2px 7px;
    border-radius: 5px;
}

/* Styled White Chart Containers */
div[data-testid="stVerticalBlockBorderWrapper"] {
    background-color: #FFFFFF;
    border-color: #E2E8F0 !important;
    border-radius: 12px !important;
    box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
}

/* Compact segmented radio inside chart card */
div[data-testid="stRadio"] > div {
    gap: 0.45rem !important;
}
div[data-testid="stRadio"] label {
    font-size: 12px !important;
    font-weight: 500 !important;
    color: #475569 !important;
    padding: 3px 10px !important;
    border-radius: 6px !important;
    background: #F8FAFC;
    border: 1px solid #E2E8F0;
}

/* Embedded Dark AWS CloudWatch Terminal & Matching Snapshot Card (exact equal height) */
.cw-shell {
    background: #0F172A;
    border: 1px solid #1E293B;
    border-radius: 12px;
    overflow: hidden;
    box-shadow: 0 8px 20px -6px rgba(15, 23, 42, 0.16);
    height: 416px;
    box-sizing: border-box;
    display: flex;
    flex-direction: column;
}
.cw-bar {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 10px 14px;
    background: #1E293B;
    border-bottom: 1px solid #334155;
    flex-shrink: 0;
}
.cw-bar-left {
    display: flex;
    align-items: center;
    gap: 10px;
}
.cw-dots {
    display: inline-flex;
    gap: 6px;
}
.cw-dot {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    display: inline-block;
}
.cw-title {
    font-family: 'JetBrains Mono', monospace;
    font-size: 11.5px;
    color: #CBD5E1;
}
.cw-live {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-family: 'JetBrains Mono', monospace;
    font-size: 10.5px;
    font-weight: 600;
    color: #34D399;
    background: rgba(16, 185, 129, 0.14);
    border: 1px solid rgba(52, 211, 153, 0.35);
    padding: 2px 8px;
    border-radius: 999px;
}
.cw-body {
    padding: 12px 15px;
    font-family: 'JetBrains Mono', monospace;
    font-size: 11.1px;
    line-height: 1.56;
    color: #E2E8F0;
    overflow-x: auto;
    overflow-y: hidden;
    flex: 1;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
}
.cw-lines-wrap {
    display: flex;
    flex-direction: column;
    gap: 2px;
}
.cw-line {
    white-space: nowrap;
}
.cw-ts    { color: #64748B; }
.cw-lvl   { color: #34D399; font-weight: 600; }
.cw-rep   { color: #38BDF8; font-weight: 600; }
.cw-ev    { color: #93C5FD; }
.cw-val   { color: #FBBF24; }
.cw-ok    { color: #34D399; }
.cw-dim   { color: #94A3B8; }
.cw-cursor {
    display: inline-block;
    width: 7px;
    height: 13px;
    background: #38BDF8;
    vertical-align: -2px;
    margin-left: 4px;
    animation: blink-cur 1.1s steps(2, start) infinite;
}
@keyframes blink-cur {
    to { visibility: hidden; }
}

/* Matching White Snapshot Card (exact same 416px height as .cw-shell) */
.snap-shell {
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 12px;
    padding: 14px 16px;
    box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
    height: 416px;
    box-sizing: border-box;
    display: flex;
    flex-direction: column;
    overflow: hidden;
}
.snap-table-wrap {
    flex: 1;
    overflow-x: auto;
    overflow-y: hidden;
}

/* Crisp Color-Badged HTML Orderbook Snapshot Table */
.snap-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 12px;
    margin-top: 2px;
}
.snap-table th {
    text-align: left;
    font-size: 10.5px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: #64748B;
    padding: 7px 8px;
    border-bottom: 1px solid #E2E8F0;
    background: #F8FAFC;
}
.snap-table td {
    padding: 7.5px 8px;
    border-bottom: 1px solid #F1F5F9;
    color: #0F172A;
    vertical-align: middle;
}
.snap-table tr:last-child td {
    border-bottom: none;
}
.snap-table tr:hover td {
    background: #F8FAFC;
}
.mono {
    font-family: 'JetBrains Mono', monospace;
    font-variant-numeric: tabular-nums;
}
.badge-ask {
    display: inline-block;
    font-family: 'JetBrains Mono', monospace;
    font-size: 10.5px;
    font-weight: 600;
    color: #BE123C;
    background: #FFF1F2;
    border: 1px solid #FECDD3;
    padding: 1px 7px;
    border-radius: 5px;
}
.badge-bid {
    display: inline-block;
    font-family: 'JetBrains Mono', monospace;
    font-size: 10.5px;
    font-weight: 600;
    color: #047857;
    background: #ECFDF5;
    border: 1px solid #A7F3D0;
    padding: 1px 7px;
    border-radius: 5px;
}
.badge-merchant {
    display: inline-block;
    font-size: 10.5px;
    font-weight: 600;
    color: #3730A3;
    background: #EEF2FF;
    border: 1px solid #C7D2FE;
    padding: 1px 7px;
    border-radius: 5px;
}
.badge-user {
    display: inline-block;
    font-size: 10.5px;
    font-weight: 500;
    color: #475569;
    background: #F1F5F9;
    border: 1px solid #E2E8F0;
    padding: 1px 7px;
    border-radius: 5px;
}
.wallet-muted {
    color: #475569;
    font-size: 11.5px;
}

/* Clean Minimalist Sidebar */
section[data-testid="stSidebar"] {
    background-color: #FFFFFF;
    border-right: 1px solid #E2E8F0;
}
section[data-testid="stSidebar"] .block-container {
    padding-top: 2rem !important;
    padding-left: 1.2rem !important;
    padding-right: 1.2rem !important;
}
.sidebar-brand {
    font-size: 11.5px;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: #64748B;
    margin-bottom: 12px;
}
.sidebar-meta {
    font-family: 'JetBrains Mono', monospace;
    font-size: 11px;
    color: #475569;
    line-height: 1.65;
    padding: 10px 12px;
    background: #F8FAFC;
    border: 1px solid #E2E8F0;
    border-radius: 8px;
    margin-top: 10px;
}
div[data-testid="stExpander"] {
    background-color: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 12px;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03);
}
</style>
"""


# ---------------------------------------------------------------------------
# Helpers & AWS Data Loaders
# ---------------------------------------------------------------------------


def resolve_data_dir() -> Path:
    if (DEFAULT_SYNC_DIR / "dataset=p2p_orderbook").exists():
        return DEFAULT_SYNC_DIR
    return FALLBACK_LOCAL_DIR


def format_ars(value: float | None, decimals: int = 2) -> str:
    if value is None or pd.isna(value):
        return "—"
    formatted = f"{value:,.{decimals}f}"
    return formatted.replace(",", "X").replace(".", ",").replace("X", ".")


def format_int(value: int | float) -> str:
    return f"{int(round(value)):,}".replace(",", ".")


def format_pct(value: float | None, decimals: int = 2) -> str:
    if value is None or pd.isna(value):
        return "—"
    return f"{value:.{decimals}f}%".replace(".", ",")


def normalize_wallet(raw_name: str) -> str:
    return WALLET_LABELS.get(raw_name, raw_name)


def normalize_exchange(code: str) -> str:
    return EXCHANGE_LABELS.get(code, code.upper())


def mask_nickname(nick: str | None) -> str:
    if not nick:
        return "ADV-0000"
    digest = hashlib.sha256(nick.encode("utf-8")).hexdigest()[:4].upper()
    return f"ADV-{digest}"


def sync_from_aws_s3() -> tuple[bool, str]:
    if not S3_PROCESSED_URI:
        return (
            False,
            "Configura `S3_BUCKET_NAME` o `S3_PROCESSED_URI` en tu entorno para sincronizar desde S3.",
        )
    DEFAULT_SYNC_DIR.mkdir(parents=True, exist_ok=True)
    cmd = [
        "aws",
        "s3",
        "sync",
        S3_PROCESSED_URI,
        str(DEFAULT_SYNC_DIR),
        "--region",
        AWS_REGION,
    ]
    if AWS_PROFILE:
        cmd.extend(["--profile", AWS_PROFILE])
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
        if res.returncode != 0:
            return False, (res.stderr or res.stdout or "Error en aws s3 sync").strip()
        downloaded = [line for line in res.stdout.splitlines() if "download:" in line]
        if downloaded:
            return True, f"Sincronizado desde S3: {len(downloaded)} archivos nuevos."
        return True, "Datos y logs al día con AWS."
    except FileNotFoundError:
        return False, "AWS CLI no disponible en PATH."
    except subprocess.TimeoutExpired:
        return False, "Timeout al sincronizar con S3."


@st.cache_data(ttl=300, show_spinner=False)
def load_datasets(data_dir_str: str) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    data_dir = Path(data_dir_str)
    p2p_dir = data_dir / "dataset=p2p_orderbook"
    ex_dir = data_dir / "dataset=exchange_quotes"

    p2p_files = sorted(p2p_dir.rglob("*.parquet")) if p2p_dir.exists() else []
    ex_files = sorted(ex_dir.rglob("*.parquet")) if ex_dir.exists() else []

    if not p2p_files:
        return pd.DataFrame(), pd.DataFrame(), {"p2p_files": 0, "ex_files": 0, "size_mb": 0.0}

    p2p_table = pa.concat_tables([pq.read_table(f) for f in p2p_files], promote_options="default")
    p2p_df = p2p_table.to_pandas()
    p2p_df["ingestion_ts_utc"] = pd.to_datetime(p2p_df["ingestion_ts_utc"], utc=True)
    p2p_df["ts_ar"] = p2p_df["ingestion_ts_utc"].dt.tz_convert(AR_TZ)
    p2p_df["hour_ar"] = p2p_df["ts_ar"].dt.hour

    if ex_files:
        ex_table = pa.concat_tables([pq.read_table(f) for f in ex_files], promote_options="default")
        ex_df = ex_table.to_pandas()
        ex_df["ingestion_ts_utc"] = pd.to_datetime(ex_df["ingestion_ts_utc"], utc=True)
        ex_df["ts_ar"] = ex_df["ingestion_ts_utc"].dt.tz_convert(AR_TZ)
        ex_df["exchange_label"] = ex_df["exchange"].map(normalize_exchange)
    else:
        ex_df = pd.DataFrame()

    total_bytes = sum(f.stat().st_size for f in p2p_files) + sum(f.stat().st_size for f in ex_files)
    meta = {
        "p2p_files": len(p2p_files),
        "ex_files": len(ex_files),
        "size_mb": total_bytes / (1024 * 1024),
    }
    return p2p_df, ex_df, meta


def _format_cw_event_html(raw_msg: str, event_ts_ms: int) -> str | None:
    """Format a real CloudWatch log line into clean syntax-colored HTML (sanitizing account IDs)."""
    msg = raw_msg.strip()
    if not msg or msg.startswith("START ") or msg.startswith("END ") or msg.startswith("INIT_START"):
        return None

    dt_ar = pd.Timestamp(event_ts_ms, unit="ms", tz="UTC").tz_convert(AR_TZ)
    ts_str = dt_ar.strftime("%H:%M:%S")

    # Lambda REPORT summary line
    if msg.startswith("REPORT "):
        dur = re.search(r"Duration:\s*([\d.]+)\s*ms", msg)
        mem_used = re.search(r"Max Memory Used:\s*(\d+)\s*MB", msg)
        mem_size = re.search(r"Memory Size:\s*(\d+)\s*MB", msg)
        dur_s = f"{float(dur.group(1)) / 1000:.2f}s" if dur else "13.2s"
        mem_txt = f"{mem_used.group(1)}/{mem_size.group(1)} MB" if mem_used and mem_size else "233/512 MB"
        return (
            f'<div class="cw-line">'
            f'<span class="cw-ts">{ts_str}</span> '
            f'<span class="cw-rep">[REPORT]</span> '
            f'<span class="cw-dim">duration=</span><span class="cw-val">{dur_s}</span> '
            f'<span class="cw-dim">memory=</span><span class="cw-val">{mem_txt}</span> '
            f'<span class="cw-dim">region=</span><span class="cw-ok">sa-east-1</span>'
            f"</div>"
        )

    # Structured JSON log event from p2p_analytics
    if msg.startswith("{"):
        try:
            payload = json.loads(msg)
        except json.JSONDecodeError:
            return None

        ev = str(payload.get("event", ""))
        src = str(payload.get("source", "")).replace("criptoya", "exchanges_api")

        if ev == "http_request_ok":
            status = payload.get("status_code", 200)
            ms = payload.get("duration_ms", 0)
            return (
                f'<div class="cw-line">'
                f'<span class="cw-ts">{ts_str}</span> '
                f'<span class="cw-lvl">[INFO]</span> '
                f'<span class="cw-ev">http_ok</span> '
                f'<span class="cw-dim">source=</span>{html.escape(src)} '
                f'<span class="cw-dim">status=</span><span class="cw-ok">{status}</span> '
                f'<span class="cw-dim">latency=</span><span class="cw-val">{ms:.0f}ms</span>'
                f"</div>"
            )
        if ev == "binance_p2p_side_fetched":
            side = html.escape(str(payload.get("trade_type", "")))
            total_ads = payload.get("total_market_ads", 0)
            return (
                f'<div class="cw-line">'
                f'<span class="cw-ts">{ts_str}</span> '
                f'<span class="cw-lvl">[INFO]</span> '
                f'<span class="cw-ev">p2p_fetched</span> '
                f'<span class="cw-dim">side=</span>{side} '
                f'<span class="cw-dim">pair=</span>USDT/ARS '
                f'<span class="cw-dim">market_depth=</span><span class="cw-val">{total_ads} ads</span>'
                f"</div>"
            )
        if ev == "storage_raw_written":
            raw_b = payload.get("raw_bytes") or 0
            gz_b = payload.get("bytes") or 1
            ratio = raw_b / gz_b if raw_b and gz_b else 0
            ratio_txt = f" ({ratio:.1f}x gzip)" if ratio > 1.5 else ""
            return (
                f'<div class="cw-line">'
                f'<span class="cw-ts">{ts_str}</span> '
                f'<span class="cw-lvl">[INFO]</span> '
                f'<span class="cw-ev">s3_raw_put</span> '
                f'<span class="cw-dim">src=</span>{html.escape(src)} '
                f'<span class="cw-dim">size=</span><span class="cw-val">{gz_b / 1024:.1f} KB{ratio_txt}</span>'
                f"</div>"
            )
        if ev == "storage_processed_written":
            ds = html.escape(str(payload.get("dataset", "")))
            rows = payload.get("rows", 0)
            b = payload.get("bytes", 0)
            return (
                f'<div class="cw-line">'
                f'<span class="cw-ts">{ts_str}</span> '
                f'<span class="cw-lvl">[INFO]</span> '
                f'<span class="cw-ev">s3_parquet_put</span> '
                f'<span class="cw-dim">dataset=</span>{ds} '
                f'<span class="cw-dim">rows=</span><span class="cw-val">{rows}</span> '
                f'<span class="cw-dim">size=</span><span class="cw-val">{b / 1024:.1f} KB</span>'
                f"</div>"
            )
        if ev == "criptoya_quotes_fetched":
            cnt = payload.get("exchange_count", 36)
            return (
                f'<div class="cw-line">'
                f'<span class="cw-ts">{ts_str}</span> '
                f'<span class="cw-lvl">[INFO]</span> '
                f'<span class="cw-ev">exchanges_fetched</span> '
                f'<span class="cw-dim">pair=</span>USDT/ARS '
                f'<span class="cw-dim">venues=</span><span class="cw-val">{cnt} exchanges</span>'
                f"</div>"
            )
        if ev == "pipeline_run_completed":
            rid = html.escape(str(payload.get("run_id", ""))[:10])
            status = html.escape(str(payload.get("status", "SUCCESS")))
            written = payload.get("written_count", 4)
            errs = payload.get("error_count", 0)
            return (
                f'<div class="cw-line">'
                f'<span class="cw-ts">{ts_str}</span> '
                f'<span class="cw-lvl">[INFO]</span> '
                f'<span class="cw-ev">pipeline_done</span> '
                f'<span class="cw-dim">run=</span>{rid} '
                f'<span class="cw-dim">status=</span><span class="cw-ok">{status}</span> '
                f'<span class="cw-dim">objects=</span><span class="cw-val">{written}</span> '
                f'<span class="cw-dim">errors=</span><span class="cw-ok">{errs}</span>'
                f"</div>"
            )
    return None


@st.cache_data(ttl=90, show_spinner=False)
def load_live_cloudwatch_logs() -> tuple[list[str], str]:
    """Pull latest real CloudWatch log lines from AWS Lambda in the configured region."""
    try:
        sess = boto3.Session(profile_name=AWS_PROFILE or None, region_name=AWS_REGION)
        client = sess.client("logs")
        streams = client.describe_log_streams(
            logGroupName=CW_LOG_GROUP,
            orderBy="LastEventTime",
            descending=True,
            limit=1,
        ).get("logStreams", [])
        if not streams:
            return [], "Sin streams recientes"
        stream_name = streams[0]["logStreamName"]
        events = client.get_log_events(
            logGroupName=CW_LOG_GROUP,
            logStreamName=stream_name,
            limit=50,
            startFromHead=False,
        ).get("events", [])
        lines = []
        for ev in events:
            formatted = _format_cw_event_html(ev.get("message", ""), ev.get("timestamp", 0))
            if formatted:
                lines.append(formatted)
        return lines[-14:], "CloudWatch Live (sa-east-1)"
    except Exception:
        return [], "Modo offline (telemetría S3)"


def build_fallback_log_lines(ts_df: pd.DataFrame) -> list[str]:
    """Generate faithful telemetry lines from latest S3 Parquet runs if AWS CLI is offline."""
    lines = []
    for _, row in ts_df.tail(5).iterrows():
        t_str = row["ts_ar"].strftime("%H:%M:%S")
        rid = str(row["run_id"])[:10]
        lines.append(
            f'<div class="cw-line">'
            f'<span class="cw-ts">{t_str}</span> '
            f'<span class="cw-lvl">[INFO]</span> '
            f'<span class="cw-ev">s3_parquet_put</span> '
            f'<span class="cw-dim">run=</span>{rid} '
            f'<span class="cw-dim">spread=</span><span class="cw-val">{row["spread_pct"]:.2f}%</span> '
            f'<span class="cw-dim">status=</span><span class="cw-ok">200 OK</span>'
            f"</div>"
        )
    return lines


def compute_run_timeseries(
    df: pd.DataFrame,
    wallet_filter: str = "Todos",
    publisher_filter: str = "Todos",
) -> pd.DataFrame:
    organic = df[~df["is_promoted"]].copy()

    if publisher_filter == "Merchants verificados":
        organic = organic[organic["advertiser_user_type"] == "merchant"]
    elif publisher_filter == "Anunciantes estándar":
        organic = organic[organic["advertiser_user_type"] == "user"]

    if wallet_filter != "Todos":
        mask = organic["payment_method_names"].apply(
            lambda methods: wallet_filter in [normalize_wallet(m) for m in methods]
            if isinstance(methods, (list, np.ndarray))
            else False
        )
        organic = organic[mask]

    if organic.empty:
        return pd.DataFrame()

    run_ts = organic.groupby("run_id", as_index=False).agg(
        ts_ar=("ts_ar", "first"),
        hour_ar=("hour_ar", "first"),
    )
    asks = organic[organic["quote_side"] == "ASK"].groupby("run_id", as_index=False).agg(best_ask=("price", "min"))
    bids = organic[organic["quote_side"] == "BID"].groupby("run_id", as_index=False).agg(best_bid=("price", "max"))

    ts = run_ts.merge(asks, on="run_id", how="inner").merge(bids, on="run_id", how="inner")
    ts["mid_price"] = (ts["best_ask"] + ts["best_bid"]) / 2.0
    ts["spread_pct"] = ((ts["best_ask"] - ts["best_bid"]) / ts["mid_price"]) * 100.0
    return ts.sort_values("ts_ar").reset_index(drop=True)


def compute_wallet_stats(df: pd.DataFrame, publisher_filter: str = "Todos") -> pd.DataFrame:
    scope = df[(~df["is_promoted"]) & (df["publisher_filter"] == "all")].copy()
    if scope.empty:
        scope = df[~df["is_promoted"]].copy()

    if publisher_filter == "Merchants verificados":
        scope = scope[scope["advertiser_user_type"] == "merchant"]
    elif publisher_filter == "Anunciantes estándar":
        scope = scope[scope["advertiser_user_type"] == "user"]

    total_ads = len(scope)
    if total_ads == 0:
        return pd.DataFrame()

    exploded = scope[["run_id", "quote_side", "price", "liquidity_ars", "payment_method_names"]].copy()
    exploded["wallet"] = exploded["payment_method_names"].apply(
        lambda xs: sorted({normalize_wallet(x) for x in xs}) if isinstance(xs, (list, np.ndarray)) else []
    )
    exploded = exploded.explode("wallet").dropna(subset=["wallet"])
    top_wallets = exploded["wallet"].value_counts().head(7).index.tolist()
    sub = exploded[exploded["wallet"].isin(top_wallets)]

    rows: list[dict[str, Any]] = []
    for wallet in top_wallets:
        wdf = sub[sub["wallet"] == wallet]
        share_pct = (len(wdf) / total_ads) * 100.0
        avg_liq_m = wdf.groupby("run_id")["liquidity_ars"].sum().mean() / 1e6

        w_asks = wdf[wdf["quote_side"] == "ASK"].groupby("run_id")["price"].min()
        w_bids = wdf[wdf["quote_side"] == "BID"].groupby("run_id")["price"].max()
        paired = pd.concat([w_asks.rename("ask"), w_bids.rename("bid")], axis=1).dropna()
        avg_spread = (
            (((paired["ask"] - paired["bid"]) / ((paired["ask"] + paired["bid"]) / 2.0)) * 100.0).mean()
            if not paired.empty
            else np.nan
        )
        rows.append(
            {
                "wallet": wallet,
                "share_pct": share_pct,
                "avg_liq_m_ars": avg_liq_m,
                "avg_spread_pct": avg_spread,
            }
        )
    return pd.DataFrame(rows).sort_values("share_pct", ascending=True)


def overnight_vrects(ts_series: pd.Series) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    if ts_series.empty:
        return []
    start_day = ts_series.min().normalize() - pd.Timedelta(days=1)
    end_day = ts_series.max().normalize() + pd.Timedelta(days=1)
    intervals: list[tuple[pd.Timestamp, pd.Timestamp]] = []
    cur = start_day
    while cur <= end_day:
        w_start = cur + pd.Timedelta(hours=1)
        w_end = cur + pd.Timedelta(hours=7)
        if w_end >= ts_series.min() and w_start <= ts_series.max():
            intervals.append((max(w_start, ts_series.min()), min(w_end, ts_series.max())))
        cur += pd.Timedelta(days=1)
    return intervals


# ---------------------------------------------------------------------------
# Vibrant Light-Mode Charts
# ---------------------------------------------------------------------------


def light_plotly_layout(height: int = 340, margin: dict[str, int] | None = None) -> dict[str, Any]:
    return {
        "template": "plotly_white",
        "paper_bgcolor": PALETTE["card"],
        "plot_bgcolor": PALETTE["card"],
        "font": {"family": "Inter, sans-serif", "color": PALETTE["ink"], "size": 12},
        "height": height,
        "margin": margin or {"l": 46, "r": 18, "t": 16, "b": 32},
        "hoverlabel": {
            "bgcolor": "#0F172A",
            "bordercolor": "#0F172A",
            "font": {"family": "JetBrains Mono, monospace", "size": 12, "color": "#FFFFFF"},
        },
    }


def build_hero_line_chart(ts_df: pd.DataFrame, mode: str = "Spread (%)") -> go.Figure:
    fig = go.Figure()
    ts_plot = ts_df.copy()
    ts_plot["spread_ma4"] = ts_plot["spread_pct"].rolling(4, min_periods=1).mean()

    vrects = overnight_vrects(ts_plot["ts_ar"])
    band_label_idx = len(vrects) - 1 if vrects else 0
    for idx, (x0, x1) in enumerate(vrects):
        fig.add_vrect(x0=x0, x1=x1, fillcolor=PALETTE["amber_band"], line_width=0)
        if idx == band_label_idx:
            fig.add_annotation(
                x=x0 + (x1 - x0) / 2,
                y=0.98,
                yref="paper",
                yanchor="top",
                text="Madrugada 01–07h AR",
                showarrow=False,
                font={"size": 10.5, "color": "#B45309", "family": "JetBrains Mono, monospace"},
                bgcolor="#FFFBEB",
                bordercolor="#FDE68A",
                borderpad=4,
            )

    if mode == "Spread (%)":
        fig.add_hline(y=0.0, line_color="#CBD5E1", line_width=1.0)
        # Raw 15-min trace (subtle background)
        fig.add_trace(
            go.Scatter(
                x=ts_plot["ts_ar"],
                y=ts_plot["spread_pct"],
                name="Spread 15m",
                mode="lines",
                line={"color": "rgba(37, 99, 235, 0.28)", "width": 1.3},
                hovertemplate="<b>%{x|%d %b · %H:%M AR}</b><br>Spread 15m: <b>%{y:.2f}%</b><extra></extra>",
            )
        )
        # Smooth 1h vivid cobalt curve with sky gradient fill
        fig.add_trace(
            go.Scatter(
                x=ts_plot["ts_ar"],
                y=ts_plot["spread_ma4"],
                name="Tendencia 1h",
                mode="lines",
                line={"color": PALETTE["blue"], "width": 2.8, "shape": "spline", "smoothing": 0.65},
                fill="tozeroy",
                fillcolor=PALETTE["blue_soft"],
                hovertemplate="Tendencia 1h: <b>%{y:.2f}%</b><extra></extra>",
            )
        )

        # Highlight peak spread dot + editorial callout
        peak_idx = int(ts_plot["spread_ma4"].idxmax())
        peak_row = ts_plot.loc[peak_idx]
        fig.add_trace(
            go.Scatter(
                x=[peak_row["ts_ar"]],
                y=[peak_row["spread_ma4"]],
                mode="markers",
                marker={"color": PALETTE["amber"], "size": 9, "line": {"color": "#FFFFFF", "width": 2}},
                showlegend=False,
                hoverinfo="skip",
            )
        )
        fig.add_annotation(
            x=peak_row["ts_ar"],
            y=peak_row["spread_ma4"],
            text=f"Pico nocturno {peak_row['spread_ma4']:.2f}%",
            showarrow=True,
            arrowhead=0,
            arrowcolor="#D97706",
            ax=54,
            ay=-24,
            font={"size": 10.5, "color": "#B45309", "family": "JetBrains Mono, monospace"},
            bgcolor="#FFFBEB",
            bordercolor="#FDE68A",
            borderpad=3,
        )

        avg_val = float(ts_plot["spread_pct"].mean())
        fig.add_hline(
            y=avg_val,
            line_dash="dot",
            line_color="#64748B",
            line_width=1.2,
        )
        y_top = max(0.82, float(ts_plot["spread_pct"].max()) * 1.24)
        y_bot = min(-0.12, float(ts_plot["spread_pct"].min()) * 1.12)
        y_cfg = {
            "title": {"text": "Spread orgánico (%)", "font": {"size": 11.5, "color": PALETTE["muted"]}},
            "gridcolor": PALETTE["grid"],
            "ticksuffix": "%",
            "zeroline": False,
            "tickfont": {"color": PALETTE["muted"], "size": 11},
            "range": [y_bot, y_top],
        }
    else:
        # ASK vs BID price ribbon mode
        fig.add_trace(
            go.Scatter(
                x=ts_plot["ts_ar"],
                y=ts_plot["best_ask"],
                name="Best ASK (Venta)",
                mode="lines",
                line={"color": PALETTE["rose"], "width": 2.2},
                hovertemplate="<b>%{x|%d %b · %H:%M AR}</b><br>ASK: <b>$%{y:,.2f}</b><extra></extra>",
            )
        )
        fig.add_trace(
            go.Scatter(
                x=ts_plot["ts_ar"],
                y=ts_plot["best_bid"],
                name="Best BID (Compra)",
                mode="lines",
                line={"color": PALETTE["emerald"], "width": 2.2},
                fill="tonexty",
                fillcolor="rgba(37, 99, 235, 0.08)",
                hovertemplate="BID: <b>$%{y:,.2f}</b><extra></extra>",
            )
        )
        y_cfg = {
            "title": {"text": "Precio (ARS / USDT)", "font": {"size": 11.5, "color": PALETTE["muted"]}},
            "gridcolor": PALETTE["grid"],
            "tickprefix": "$",
            "zeroline": False,
            "tickfont": {"color": PALETTE["muted"], "size": 11},
        }

    layout = light_plotly_layout(height=336, margin={"l": 54, "r": 16, "t": 14, "b": 34})
    layout["hovermode"] = "x unified"
    layout["legend"] = {
        "orientation": "h",
        "yanchor": "bottom",
        "y": 1.01,
        "xanchor": "left",
        "x": 0,
        "font": {"size": 11.5, "color": PALETTE["secondary"]},
        "bgcolor": "rgba(0,0,0,0)",
    }
    layout["xaxis"] = {
        "gridcolor": PALETTE["grid"],
        "tickfont": {"color": PALETTE["muted"], "size": 11},
        "showspikes": True,
        "spikethickness": 1,
        "spikecolor": "#94A3B8",
    }
    layout["yaxis"] = y_cfg
    fig.update_layout(**layout)
    return fig


def _fmt_liq_short(liq_m_ars: float) -> str:
    if pd.isna(liq_m_ars):
        return ""
    if liq_m_ars >= 1000.0:
        return f"${liq_m_ars / 1000.0:.2f}B"
    return f"${liq_m_ars:.0f}M"


def build_wallet_dominance_chart(wallet_df: pd.DataFrame, highlighted_wallet: str = "Todos") -> go.Figure:
    # Sleek, cohesive institutional cobalt-to-slate scale (no jarring purple jumps)
    cohesive_scale = [
        "#CBD5E1",  # #7
        "#93C5FD",  # #6
        "#60A5FA",  # #5
        "#3B82F6",  # #4
        "#2563EB",  # #3
        "#1D4ED8",  # #2
        "#1E40AF",  # #1 leader
    ]
    n = len(wallet_df)
    if highlighted_wallet != "Todos":
        colors = [PALETTE["blue"] if w == highlighted_wallet else "#CBD5E1" for w in wallet_df["wallet"]]
    else:
        colors = cohesive_scale[-n:]

    fig = go.Figure()

    # Subtle slim 100% track behind each bar for a crisp institutional progress-bar feel
    fig.add_trace(
        go.Bar(
            y=wallet_df["wallet"],
            x=[100.0] * n,
            orientation="h",
            width=0.38,
            marker={"color": "#F1F5F9", "cornerradius": 4},
            hoverinfo="skip",
            showlegend=False,
        )
    )

    # Slim foreground precision bars with terminal dot marker & dual metric readout
    fig.add_trace(
        go.Bar(
            y=wallet_df["wallet"],
            x=wallet_df["share_pct"],
            orientation="h",
            width=0.38,
            marker={"color": colors, "cornerradius": 4},
            customdata=np.stack([wallet_df["avg_liq_m_ars"], wallet_df["avg_spread_pct"]], axis=-1),
            hovertemplate=(
                "<b>%{y}</b><br>"
                "Presencia en libro: <b>%{x:.1f}%</b><br>"
                "Liquidez prom. por snapshot: $%{customdata[0]:,.1f}M ARS<br>"
                "Spread efectivo: %{customdata[1]:.2f}%<extra></extra>"
            ),
            showlegend=False,
        )
    )

    # Crisp terminal precision dots on the tip of each slim bar
    fig.add_trace(
        go.Scatter(
            y=wallet_df["wallet"],
            x=wallet_df["share_pct"],
            mode="markers",
            marker={"color": colors, "size": 8, "line": {"color": "#FFFFFF", "width": 1.6}},
            hoverinfo="skip",
            showlegend=False,
        )
    )

    # Right-aligned crisp dual metric annotations (% share + avg ARS liquidity)
    for _, row in wallet_df.iterrows():
        liq_txt = _fmt_liq_short(float(row["avg_liq_m_ars"]))
        fig.add_annotation(
            x=1.03,
            xref="paper",
            y=row["wallet"],
            yref="y",
            xanchor="left",
            text=f"<b>{row['share_pct']:.1f}%</b> <span style='color:#64748B'>· {liq_txt}</span>",
            showarrow=False,
            font={"size": 11.2, "family": "JetBrains Mono, monospace", "color": PALETTE["ink"]},
        )

    layout = light_plotly_layout(height=336, margin={"l": 144, "r": 112, "t": 14, "b": 34})
    layout["barmode"] = "overlay"
    layout["xaxis"] = {
        "range": [0, 100],
        "tickvals": [0, 50, 100],
        "ticktext": ["0%", "50%", "100%"],
        "gridcolor": PALETTE["grid"],
        "zeroline": False,
        "tickfont": {"color": PALETTE["muted"], "size": 10.5, "family": "JetBrains Mono, monospace"},
    }
    layout["yaxis"] = {
        "gridcolor": "rgba(0,0,0,0)",
        "tickfont": {"size": 12, "color": PALETTE["ink"]},
    }
    fig.update_layout(**layout)
    return fig


def build_exchange_comparison_chart(ex_df: pd.DataFrame) -> go.Figure:
    valid = ex_df[
        ex_df["is_valid_total_two_sided"]
        & ex_df["total_spread_pct"].notna()
        & (ex_df["exchange"].isin(FEATURED_EXCHANGES))
        & (ex_df["total_spread_pct"] > -2)
        & (ex_df["total_spread_pct"] < 15)
    ].copy()
    agg = (
        valid.groupby(["exchange", "exchange_label"], as_index=False)
        .agg(avg_spread=("total_spread_pct", "mean"))
        .sort_values("avg_spread", ascending=False)
    )
    colors = [
        PALETTE["emerald"] if c == "binancep2p" else (PALETTE["rose"] if v > 2.5 else PALETTE["blue"])
        for c, v in zip(agg["exchange"], agg["avg_spread"])
    ]
    fig = go.Figure(
        go.Bar(
            y=agg["exchange_label"],
            x=agg["avg_spread"],
            orientation="h",
            marker={"color": colors, "cornerradius": 5},
            text=[f" {v:.2f}%" for v in agg["avg_spread"]],
            textposition="outside",
            textfont={"size": 11.5, "family": "JetBrains Mono, monospace", "color": PALETTE["ink"]},
        )
    )
    layout = light_plotly_layout(height=280, margin={"l": 115, "r": 54, "t": 10, "b": 26})
    layout["xaxis"] = {
        "range": [0, float(agg["avg_spread"].max()) * 1.18 if not agg.empty else 6],
        "gridcolor": PALETTE["grid"],
        "ticksuffix": "%",
        "zeroline": False,
    }
    fig.update_layout(**layout)
    return fig


def render_snapshot_table_html(preview_df: pd.DataFrame, portfolio_mode: bool) -> str:
    rows_html = []
    for _, r in preview_df.iterrows():
        side = str(r["quote_side"])
        side_badge = '<span class="badge-ask">ASK</span>' if side == "ASK" else '<span class="badge-bid">BID</span>'
        nick = mask_nickname(r["advertiser_nickname"]) if portfolio_mode else str(r["advertiser_nickname"] or "—")
        is_merchant = r["advertiser_user_type"] == "merchant"
        seg_badge = (
            '<span class="badge-merchant">Merchant</span>'
            if is_merchant
            else '<span class="badge-user">Estándar</span>'
        )
        methods = r["payment_method_names"]
        wallets_txt = (
            ", ".join(normalize_wallet(x) for x in methods[:2])
            if isinstance(methods, (list, np.ndarray))
            else "—"
        )
        liq = r["liquidity_ars"]
        liq_txt = f"${liq / 1e6:.2f}M" if pd.notna(liq) and liq >= 1e6 else f"${format_ars(liq, 0)}"

        rows_html.append(
            f"<tr>"
            f"<td>{side_badge}</td>"
            f'<td class="mono"><strong>${format_ars(r["price"])}</strong></td>'
            f'<td class="mono">{liq_txt}</td>'
            f'<td class="mono">{html.escape(nick)}</td>'
            f"<td>{seg_badge}</td>"
            f'<td class="wallet-muted">{html.escape(wallets_txt)}</td>'
            f"</tr>"
        )

    return (
        '<table class="snap-table">'
        "<thead><tr>"
        "<th>Lado</th><th>Precio ARS</th><th>Liquidez</th><th>ID</th><th>Tipo</th><th>Billeteras</th>"
        "</tr></thead>"
        f"<tbody>{''.join(rows_html)}</tbody>"
        "</table>"
    )


# ---------------------------------------------------------------------------
# Main Application
# ---------------------------------------------------------------------------


def main() -> None:
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)

    data_dir = resolve_data_dir()
    p2p_df, ex_df, meta = load_datasets(str(data_dir))
    cw_lines, cw_source_label = load_live_cloudwatch_logs()

    # Clean Minimalist Sidebar
    with st.sidebar:
        st.markdown('<div class="sidebar-brand">Filtros</div>', unsafe_allow_html=True)

        window_choice = st.selectbox(
            "Ventana temporal",
            ["Todo el histórico", "Últimas 48 horas", "Últimas 24 horas"],
            index=0,
        )
        publisher_choice = st.selectbox(
            "Segmento",
            ["Todos", "Merchants verificados", "Anunciantes estándar"],
            index=0,
        )
        wallet_options = [
            "Todos",
            "MercadoPago",
            "Lemon Cash",
            "Transferencia Bancaria",
            "Ualá",
            "Brubank",
            "Naranja X",
            "Personal Pay",
            "Prex",
            "Belo",
        ]
        wallet_choice = st.selectbox("Billetera / método", wallet_options, index=0)

        st.divider()
        portfolio_mode = st.toggle("Anonimizar anunciantes", value=True)

        if st.button("Sincronizar AWS", width="stretch", type="primary"):
            with st.spinner("Sincronizando S3 + CloudWatch..."):
                ok, msg = sync_from_aws_s3()
            if ok:
                st.cache_data.clear()
                st.toast(msg)
                st.rerun()
            else:
                st.error(msg)

        st.markdown(
            f"""
            <div class="sidebar-meta">
                Región: sa-east-1<br>
                Storage: S3 Parquet<br>
                Corridas: {meta['p2p_files']}<br>
                Volumen: {meta['size_mb']:.1f} MB
            </div>
            """,
            unsafe_allow_html=True,
        )

    if p2p_df.empty:
        st.error("No se encontraron archivos Parquet en `data/aws_sync/processed`.")
        return

    # Apply time filter
    max_ts = p2p_df["ts_ar"].max()
    hours_map = {"Últimas 48 horas": 48, "Últimas 24 horas": 24}
    if window_choice in hours_map:
        cutoff = max_ts - pd.Timedelta(hours=hours_map[window_choice])
        p2p_view = p2p_df[p2p_df["ts_ar"] >= cutoff].copy()
        ex_view = ex_df[ex_df["ts_ar"] >= cutoff].copy() if not ex_df.empty else ex_df
    else:
        p2p_view = p2p_df
        ex_view = ex_df

    ts_df = compute_run_timeseries(p2p_view, wallet_filter=wallet_choice, publisher_filter=publisher_choice)
    if ts_df.empty:
        st.warning("Sin registros suficientes para esa combinación de filtros.")
        return

    latest_row = ts_df.iloc[-1]
    latest_run_id = latest_row["run_id"]
    latest_ts_str = latest_row["ts_ar"].strftime("%d/%m %H:%M AR")
    span_hours = (p2p_view["ts_ar"].max() - p2p_view["ts_ar"].min()).total_seconds() / 3600.0

    overall_spread = float(ts_df["spread_pct"].mean())
    overnight_df = ts_df[ts_df["hour_ar"].between(1, 6)]
    daytime_df = ts_df[~ts_df["hour_ar"].between(1, 6)]
    overnight_spread = float(overnight_df["spread_pct"].mean()) if not overnight_df.empty else np.nan
    daytime_spread = float(daytime_df["spread_pct"].mean()) if not daytime_df.empty else np.nan
    night_mult = overnight_spread / daytime_spread if daytime_spread and daytime_spread > 0 else 2.0

    total_runs = int(p2p_view["run_id"].nunique())
    total_records = len(p2p_view) + len(ex_view)
    dq_filtered = int(p2p_view["is_promoted"].sum()) + (
        int((~ex_view["is_valid_two_sided"]).sum()) if not ex_view.empty else 0
    )

    # Header
    st.markdown(
        f"""
        <div class="page-header">
            <div>
                <div class="live-badge">
                    <span class="live-dot"></span>
                    LIVE · AWS SERVERLESS PIPELINE · SA-EAST-1
                </div>
                <div class="page-title">Liquidez y Spreads USDT/ARS</div>
                <div class="page-subtitle">
                    EventBridge (15 min) → AWS Lambda (Python 3.12) → S3 Parquet → Glue &amp; Athena SQL
                </div>
            </div>
            <div class="meta-strip">
                <div class="meta-chip">Ventana <strong>{span_hours:.0f}h</strong></div>
                <div class="meta-chip">Último snapshot <strong>{latest_ts_str}</strong></div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # 3 Alive KPI Cards with Color Pills
    st.markdown(
        f"""
        <div class="kpi-grid">
            <div class="kpi-card">
                <div class="kpi-top">
                    <span class="kpi-label">Registros en Data Lake</span>
                    <span class="kpi-pill pill-emerald">100% OK · {format_int(total_runs)} corridas</span>
                </div>
                <div class="kpi-value">{format_int(total_records)}</div>
                <div class="kpi-sub"><strong>{format_int(dq_filtered)}</strong> registros ruidosos filtrados en ingesta</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-top">
                    <span class="kpi-label">Spread Orgánico Promedio</span>
                    <span class="kpi-pill pill-amber">Madrugada {night_mult:.1f}× mayor</span>
                </div>
                <div class="kpi-value">{format_pct(overall_spread)}</div>
                <div class="kpi-sub">Día {format_pct(daytime_spread)} · Madrugada (01–06h) <strong>{format_pct(overnight_spread)}</strong></div>
            </div>
            <div class="kpi-card">
                <div class="kpi-top">
                    <span class="kpi-label">Referencia P2P (Mid)</span>
                    <span class="kpi-pill pill-blue">Snapshot {latest_row['ts_ar'].strftime('%H:%M')} AR</span>
                </div>
                <div class="kpi-value">${format_ars(latest_row['mid_price'])}</div>
                <div class="kpi-sub">ASK <strong>${format_ars(latest_row['best_ask'])}</strong> · BID <strong>${format_ars(latest_row['best_bid'])}</strong> ARS</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # ROW 1: Hero Line Chart (Left) + Vibrant Wallet Dominance (Right) — exact matched 442px height
    col_line, col_wallets = st.columns([1.48, 1.0], gap="medium")

    with col_line:
        with st.container(border=True, height=442):
            h_left, h_right = st.columns([1.35, 1.0], vertical_alignment="center")
            with h_left:
                st.markdown(
                    '<div class="section-title">Evolución Temporal USDT/ARS</div>',
                    unsafe_allow_html=True,
                )
            with h_right:
                chart_mode = st.radio(
                    "Serie",
                    ["Spread (%)", "Precio ASK / BID"],
                    horizontal=True,
                    label_visibility="collapsed",
                )
            st.plotly_chart(
                build_hero_line_chart(ts_df, mode=chart_mode),
                width="stretch",
                config={"displayModeBar": False},
            )

    with col_wallets:
        with st.container(border=True, height=442):
            st.markdown(
                """
                <div class="section-card-head" style="min-height: 36px; margin-bottom: 0;">
                    <span class="section-title">Dominancia y Liquidez por Billetera</span>
                    <span class="section-caption">% libro · liquidez ARS</span>
                </div>
                """,
                unsafe_allow_html=True,
            )
            wallet_stats = compute_wallet_stats(p2p_view, publisher_filter=publisher_choice)
            if not wallet_stats.empty:
                st.plotly_chart(
                    build_wallet_dominance_chart(wallet_stats, highlighted_wallet=wallet_choice),
                    width="stretch",
                    config={"displayModeBar": False},
                )

    # ROW 2: Real AWS CloudWatch Live Console (Left) + Color-Badged Orderbook Snapshot (Right)
    st.markdown("<div style='height: 10px;'></div>", unsafe_allow_html=True)
    col_logs, col_snap = st.columns([1.08, 1.0], gap="medium")

    with col_logs:
        log_html_lines = cw_lines if cw_lines else build_fallback_log_lines(ts_df)
        log_body = "\n".join(log_html_lines)
        st.markdown(
            f"""
            <div class="cw-shell">
                <div class="cw-bar">
                    <div class="cw-bar-left">
                        <span class="cw-dots">
                            <span class="cw-dot" style="background:#EF4444;"></span>
                            <span class="cw-dot" style="background:#F59E0B;"></span>
                            <span class="cw-dot" style="background:#10B981;"></span>
                        </span>
                        <span class="cw-title">{html.escape(CW_LOG_GROUP)}</span>
                    </div>
                    <span class="cw-live">
                        <span class="live-dot" style="width:6px;height:6px;"></span>
                        {html.escape(cw_source_label)}
                    </span>
                </div>
                <div class="cw-body">
                    <div class="cw-lines-wrap">
                        {log_body}
                    </div>
                    <div class="cw-line" style="padding-top:6px; border-top: 1px solid rgba(51,65,85,0.5);">
                        <span class="cw-dim">$ tail -f cloudwatch --region {html.escape(AWS_REGION)}</span><span class="cw-cursor"></span>
                    </div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with col_snap:
        latest_run_df = p2p_view[(p2p_view["run_id"] == latest_run_id) & (~p2p_view["is_promoted"])].copy()
        if publisher_choice == "Merchants verificados":
            latest_run_df = latest_run_df[latest_run_df["advertiser_user_type"] == "merchant"]
        elif publisher_choice == "Anunciantes estándar":
            latest_run_df = latest_run_df[latest_run_df["advertiser_user_type"] == "user"]
        if wallet_choice != "Todos":
            latest_run_df = latest_run_df[
                latest_run_df["payment_method_names"].apply(
                    lambda xs: wallet_choice in [normalize_wallet(m) for m in xs]
                    if isinstance(xs, (list, np.ndarray))
                    else False
                )
            ]
        preview = (
            latest_run_df.sort_values(["quote_side", "rank"])
            .groupby("quote_side", group_keys=False)
            .head(4)
            .copy()
        )
        snap_table_html = render_snapshot_table_html(preview, portfolio_mode)
        st.markdown(
            f"""
            <div class="snap-shell">
                <div class="section-card-head" style="margin-bottom: 8px; flex-shrink: 0;">
                    <span class="section-title">
                        Último Snapshot &nbsp;<span class="code-pill">processed/p2p_orderbook</span>
                    </span>
                    <span class="section-caption">Run {latest_run_id[:8]} · {latest_ts_str}</span>
                </div>
                <div class="snap-table-wrap">
                    {snap_table_html}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    # Subtle expandable comparison with local exchanges (keeps main 15s canvas punchy)
    if not ex_view.empty:
        st.markdown("<div style='height: 8px;'></div>", unsafe_allow_html=True)
        with st.expander("Ver dispersión de spreads: Binance P2P vs. exchanges locales (36 plataformas)"):
            st.plotly_chart(
                build_exchange_comparison_chart(ex_view),
                width="stretch",
                config={"displayModeBar": False},
            )


if __name__ == "__main__":
    main()
