"""Local timed collector for Phase 1 multi-hour dataset collection (Option 1).

Persists every snapshot atomically to disk (raw JSON + processed Parquet) immediately
on each run before sleeping, includes randomized jitter and an anti-ban circuit breaker
for HTTP 451 / HTTP 429 / consecutive failures.

Examples:
    python scripts/run_local_collector.py --interval-minutes 15 --hours 4
    python scripts/run_local_collector.py --interval-minutes 10 --hours 6
    python scripts/run_local_collector.py --max-runs 3 --interval-minutes 5
"""

from __future__ import annotations

import argparse
import math
import random
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

import pyarrow.parquet as pq

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from p2p_analytics.config import PipelineConfig  # noqa: E402
from p2p_analytics.pipeline import PipelineRunResult, run_ingestion_pipeline  # noqa: E402


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run periodic local ingestion safely with jitter, atomic writes, and anti-ban circuit breaker."
    )
    parser.add_argument(
        "--interval-minutes",
        type=float,
        default=15.0,
        help="Minutes between runs (default: 15.0; minimum recommended: 5.0)",
    )
    parser.add_argument(
        "--hours",
        type=float,
        default=4.0,
        help="Total duration in hours (default: 4.0). Ignored if --max-runs is provided.",
    )
    parser.add_argument(
        "--max-runs",
        type=int,
        default=None,
        help="Exact number of runs to execute (overrides --hours).",
    )
    parser.add_argument(
        "--jitter-seconds",
        type=float,
        default=25.0,
        help="Random +/- jitter in seconds added to sleep interval (default: 25.0)",
    )
    parser.add_argument(
        "--inter-side-delay",
        type=float,
        default=1.0,
        help="Seconds to pause between Binance BUY and SELL requests (default: 1.0)",
    )
    parser.add_argument(
        "--max-consecutive-errors",
        type=int,
        default=3,
        help="Stop collector after N consecutive runs with errors (default: 3)",
    )
    parser.add_argument("--asset", default="USDT", help="Crypto asset (default: USDT)")
    parser.add_argument("--fiat", default="ARS", help="Fiat currency (default: ARS)")
    parser.add_argument("--rows", type=int, default=20, help="Ads per page in Binance P2P (default: 20)")
    parser.add_argument("--pages", type=int, default=5, help="Pages per side in Binance P2P (default: 5 -> Top 100)")
    parser.add_argument(
        "--publisher-type",
        default="all",
        help="Binance publisherType: 'all' (merchants + non-merchants) or 'merchant' (default: all)",
    )
    parser.add_argument(
        "--volume",
        type=float,
        default=500.0,
        help="Reference CriptoYa volume in asset units (default: 500)",
    )
    parser.add_argument(
        "--data-dir",
        default="data",
        help="Local Data Lake directory (relative paths resolve under repo root; default: data)",
    )
    parser.add_argument(
        "--verbose-logs",
        action="store_true",
        help="Show full INFO structured JSON logs in addition to the live table",
    )
    return parser.parse_args()


def _resolve_data_dir(raw_dir: str) -> Path:
    path = Path(raw_dir)
    return path if path.is_absolute() else (PROJECT_ROOT / path).resolve()


def _compute_sleep_seconds(
    base_seconds: float,
    jitter_seconds: float,
    rng: Callable[[float, float], float] = random.uniform,
) -> float:
    capped_jitter = min(max(0.0, jitter_seconds), base_seconds * 0.25)
    if capped_jitter == 0:
        return max(1.0, base_seconds)
    return max(1.0, base_seconds + rng(-capped_jitter, capped_jitter))


def _interruptible_sleep(seconds: float) -> None:
    """Sleep in 1-second increments so Ctrl+C responds immediately on Windows."""
    deadline = time.monotonic() + seconds
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(1.0, remaining))


def should_trip_circuit_breaker(
    result: PipelineRunResult,
    consecutive_error_runs: int,
    max_consecutive_errors: int,
) -> str | None:
    """Return a human-readable stop reason if an anti-ban safety threshold is reached."""
    for source, err_msg in result.errors.items():
        if "GeoBlockedError" in err_msg or "HTTP 451" in err_msg:
            return f"Bloqueo geografico detectado en {source} (HTTP 451). Deteniendo por seguridad."
        if "RateLimitError" in err_msg or "HTTP 429" in err_msg:
            return f"Rate limit detectado en {source} (HTTP 429). Deteniendo para evitar ban."
    if consecutive_error_runs >= max_consecutive_errors:
        return (
            f"Se alcanzaron {consecutive_error_runs} corridas consecutivas con errores. "
            "Deteniendo preventivamente."
        )
    return None


def _count_dataset_inventory(data_dir: Path, dataset: str) -> tuple[int, int, float]:
    files = sorted((data_dir / "processed" / f"dataset={dataset}").glob("**/*.parquet"))
    if not files:
        return 0, 0, 0.0
    total_rows = sum(pq.ParquetFile(f).metadata.num_rows for f in files)
    total_kb = sum(f.stat().st_size for f in files) / 1024.0
    return len(files), total_rows, total_kb


def _format_run_row(run_num: int, planned_runs: int, result: PipelineRunResult) -> str:
    local_time = datetime.now().strftime("%H:%M:%S")
    if result.binance_summary and result.binance_summary.best_ask is not None:
        ask_s = f"{result.binance_summary.best_ask:8.2f}"
        bid_s = (
            f"{result.binance_summary.best_bid:8.2f}"
            if result.binance_summary.best_bid is not None
            else "     N/A"
        )
        spd_s = (
            f"{result.binance_summary.spread_pct:6.3f}%"
            if result.binance_summary.spread_pct is not None
            else "    N/A"
        )
    else:
        ask_s, bid_s, spd_s = "     N/A", "     N/A", "    N/A"

    if result.criptoya_summary and result.criptoya_summary.highest_total_bid is not None:
        cy_s = (
            f"{result.criptoya_summary.highest_total_bid_exchange} "
            f"{result.criptoya_summary.highest_total_bid:.2f}"
        )
    else:
        cy_s = "N/A"

    return (
        f"  #{run_num:02d}/{planned_runs:02d} | {local_time} | {result.status:<15s} | "
        f"Ask {ask_s} | Bid {bid_s} | Spd {spd_s} | MaxBid CY: {cy_s:<22s} | "
        f"Archivos: {len(result.written_files)}"
    )


def _print_final_inventory(data_dir: Path, completed_runs: int, stop_reason: str) -> None:
    print("\n" + "=" * 106)
    print(f"FIN DE RECOLECCION LOCAL ({stop_reason})")
    print("=" * 106)
    print(f"  Corridas ejecutadas en esta sesion : {completed_runs}")
    print(f"  Carpeta Data Lake local            : {data_dir}")
    for dataset in ("p2p_orderbook", "exchange_quotes"):
        n_files, n_rows, kb = _count_dataset_inventory(data_dir, dataset)
        print(
            f"  Dataset {dataset:<18s}         : "
            f"{n_files} archivo(s) Parquet | {n_rows:,} filas acumuladas | {kb:.1f} KB"
        )
    print("\n  Todos los datos ya estan guardados de forma permanente en disco.")
    print("  Para inspeccionarlos o exportar a CSV:")
    print("    .\\.venv\\Scripts\\python.exe scripts/inspect_parquet.py")
    print("    .\\.venv\\Scripts\\python.exe scripts/inspect_parquet.py --export-csv")
    print("=" * 106)


def main() -> None:
    args = _parse_args()
    if args.interval_minutes <= 0:
        raise SystemExit("--interval-minutes debe ser mayor que 0.")

    data_dir = _resolve_data_dir(args.data_dir)
    base_sleep_seconds = args.interval_minutes * 60.0
    if args.max_runs is not None:
        planned_runs = max(1, args.max_runs)
    else:
        planned_runs = max(1, math.floor((args.hours * 60.0) / args.interval_minutes) + 1)

    pub = (
        None
        if args.publisher_type.strip().lower() in {"", "all", "none"}
        else args.publisher_type.strip()
    )

    config = PipelineConfig(
        storage_backend="local",
        local_data_dir=data_dir,
        asset=args.asset.upper(),
        fiat=args.fiat.upper(),
        binance_p2p_rows=args.rows,
        binance_p2p_pages=args.pages,
        binance_p2p_publisher_type=pub,
        criptoya_volume=args.volume,
        binance_inter_side_delay_seconds=max(0.0, args.inter_side_delay),
        log_level="INFO" if args.verbose_logs else "WARNING",
    )

    print("=" * 106)
    print("COLECTOR LOCAL FASE 1 - BINANCE P2P + CRIPTOYA (ESCRITURA ATOMICA POR CORRIDA)")
    print("=" * 106)
    print(
        f"  Par: {config.asset}/{config.fiat} | Publisher: {config.binance_p2p_publisher_type or 'all'} | "
        f"Intervalo: {args.interval_minutes:.1f} min (+/- {args.jitter_seconds:.0f}s jitter)"
    )
    print(
        f"  Corridas planificadas: {planned_runs} | Guardado inmediato en: {data_dir}"
    )
    print("  Presiona Ctrl+C en cualquier momento para detener de forma segura (no se pierde nada).")
    print("-" * 106)

    completed_runs = 0
    consecutive_errors = 0
    stop_reason = "Plan completado"

    try:
        for run_num in range(1, planned_runs + 1):
            result = run_ingestion_pipeline(config=config)
            completed_runs += 1
            print(_format_run_row(run_num, planned_runs, result), flush=True)

            if result.errors:
                consecutive_errors += 1
                for src, msg in result.errors.items():
                    print(f"    [AVISO] {src}: {msg}", flush=True)
            else:
                consecutive_errors = 0

            trip_reason = should_trip_circuit_breaker(
                result, consecutive_errors, args.max_consecutive_errors
            )
            if trip_reason:
                stop_reason = trip_reason
                print(f"\n  [CIRCUIT BREAKER] {trip_reason}", flush=True)
                break

            if run_num < planned_runs:
                sleep_sec = _compute_sleep_seconds(base_sleep_seconds, args.jitter_seconds)
                next_at = (datetime.now() + timedelta(seconds=sleep_sec)).strftime("%H:%M:%S")
                mins, secs = divmod(int(round(sleep_sec)), 60)
                print(
                    f"    -> Guardado en disco. Proxima corrida a las {next_at} (en {mins}m {secs:02d}s)...",
                    flush=True,
                )
                _interruptible_sleep(sleep_sec)

    except KeyboardInterrupt:
        stop_reason = "Detenido manualmente con Ctrl+C"

    _print_final_inventory(data_dir, completed_runs, stop_reason)


if __name__ == "__main__":
    main()
