"""Initial Phase 1 live probe & ingestion script.

Queries Binance P2P (USDT/ARS, BUY & SELL) and CriptoYa live, persists the raw JSON
and Snappy-compressed Hive-partitioned Parquet samples under data/raw/ and
data/processed/, and prints a human-readable schema & market inspection report.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pyarrow.parquet as pq

# Ensure src/ is importable even if the package was not installed in editable mode.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from p2p_analytics.config import PipelineConfig  # noqa: E402
from p2p_analytics.pipeline import run_ingestion_pipeline  # noqa: E402


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Test Binance P2P & CriptoYa live, inspect JSON schemas, and write local Parquet samples."
    )
    parser.add_argument("--asset", default="USDT", help="Crypto asset symbol (default: USDT)")
    parser.add_argument("--fiat", default="ARS", help="Fiat currency symbol (default: ARS)")
    parser.add_argument("--rows", type=int, default=20, help="Ads per page in Binance P2P (default: 20)")
    parser.add_argument("--pages", type=int, default=5, help="Number of pages per side in Binance P2P (default: 5 -> Top 100)")
    parser.add_argument(
        "--publisher-type",
        default="all",
        help="Binance P2P publisherType: 'all' (merchants + non-merchants) or 'merchant' (default: all)",
    )
    parser.add_argument(
        "--volume",
        type=float,
        default=500.0,
        help="Reference asset volume for CriptoYa (default: 500)",
    )
    parser.add_argument(
        "--data-dir",
        default="data",
        help="Local Data Lake root directory (default: data)",
    )
    return parser.parse_args()


def _print_inspection_report(written_files: dict[str, str]) -> None:
    print("\n" + "=" * 78)
    print("1. ARCHIVOS GENERADOS (CAPA RAW JSON + CAPA PROCESSED PARQUET)")
    print("=" * 78)
    for label, path in written_files.items():
        size_kb = Path(path).stat().st_size / 1024
        print(f"  - {label:28s}: {path} ({size_kb:.1f} KB)")

    if "raw_binance_p2p" in written_files:
        raw_p2p = json.loads(Path(written_files["raw_binance_p2p"]).read_text(encoding="utf-8"))
        buy_side = raw_p2p["sides"]["BUY"]
        sell_side = raw_p2p["sides"]["SELL"]
        sample_item = (buy_side.get("data") or [{}])[0]
        print("\n" + "=" * 78)
        print("2. INSPECCION DE ESQUEMA RAW: BINANCE P2P")
        print("=" * 78)
        print(f"  - Top-level keys (BUY): {list(buy_side.keys())}")
        print(f"  - Total anuncios activos -> BUY (Ask): {buy_side.get('total')} | SELL (Bid): {sell_side.get('total')}")
        print(f"  - Item keys           : {list(sample_item.keys())}")
        print(f"  - adv keys (count)    : {len((sample_item.get('adv') or {}).keys())} campos")
        print(f"  - advertiser keys     : {len((sample_item.get('advertiser') or {}).keys())} campos")

    if "processed_p2p_orderbook" in written_files:
        table = pq.read_table(written_files["processed_p2p_orderbook"])
        rows = table.to_pylist()
        print("\n" + "=" * 78)
        print(f"3. PARQUET PROCESADO: p2p_orderbook ({table.num_rows} filas, {table.num_columns} columnas)")
        print("=" * 78)
        for side_label in ("ASK", "BID"):
            side_rows = [r for r in rows if r["quote_side"] == side_label][:5]
            print(f"\n  Top 5 {side_label} (request={side_rows[0]['request_side'] if side_rows else '-'}):")
            for r in side_rows:
                promo = " [PROMO]" if r["is_promoted"] else ""
                print(
                    f"    #{r['rank']:02d} {r['price']:>9.2f} ARS | qty={r['tradable_quantity'] or 0:>9.2f} USDT "
                    f"| liq={r['liquidity_ars'] or 0:>12,.0f} ARS | methods={r['payment_methods_csv']}{promo}"
                )

        if rows:
            r0 = rows[0]
            print(
                f"\n  Spread organico Binance P2P -> Best Ask: {r0['snapshot_best_ask']:.2f} | "
                f"Best Bid: {r0['snapshot_best_bid']:.2f} | "
                f"Spread: {r0['snapshot_spread_abs_ars']:.2f} ARS ({r0['snapshot_spread_pct']:.3f}%)"
            )

    if "processed_exchange_quotes" in written_files:
        table = pq.read_table(written_files["processed_exchange_quotes"])
        rows = table.to_pylist()
        print("\n" + "=" * 78)
        print(f"4. PARQUET PROCESADO: exchange_quotes ({table.num_rows} exchanges, {table.num_columns} columnas)")
        print("=" * 78)
        featured = ("binancep2p", "binance", "fiwind", "belo", "lemoncash", "ripio", "ripioexchange", "satoshitango")
        by_name = {r["exchange"]: r for r in rows}
        print(f"  {'Exchange':<16s} {'TotalAsk':>10s} {'TotalBid':>10s} {'Spread%':>9s} {'Arb P2P->Ex%':>13s} {'Arb Ex->P2P%':>13s}")
        print("  " + "-" * 74)
        for ex in featured:
            r = by_name.get(ex)
            if not r:
                continue
            ask_s = f"{r['total_ask']:.2f}" if r["total_ask"] is not None else "N/A"
            bid_s = f"{r['total_bid']:.2f}" if r["total_bid"] is not None else "N/A"
            sp_s = f"{r['total_spread_pct']:.2f}%" if r["total_spread_pct"] is not None else "N/A"
            arb1 = f"{r['arb_buy_p2p_sell_exchange_pct']:+.2f}%" if r["arb_buy_p2p_sell_exchange_pct"] is not None else "N/A"
            arb2 = f"{r['arb_buy_exchange_sell_p2p_pct']:+.2f}%" if r["arb_buy_exchange_sell_p2p_pct"] is not None else "N/A"
            print(f"  {ex:<16s} {ask_s:>10s} {bid_s:>10s} {sp_s:>9s} {arb1:>13s} {arb2:>13s}")

        invalid = [r["exchange"] for r in rows if not r["is_valid_two_sided"]]
        if invalid:
            print(f"\n  Exchanges con cotizacion incompleta (ask=0 o bid=0, filtrados con flag): {', '.join(invalid)}")


def main() -> None:
    args = _parse_args()
    pub = None if args.publisher_type.strip().lower() in {"", "all", "none"} else args.publisher_type.strip()

    config = PipelineConfig(
        storage_backend="local",
        local_data_dir=Path(args.data_dir),
        asset=args.asset.upper(),
        fiat=args.fiat.upper(),
        binance_p2p_rows=args.rows,
        binance_p2p_pages=args.pages,
        binance_p2p_publisher_type=pub,
        criptoya_volume=args.volume,
    )
    result = run_ingestion_pipeline(config=config)
    _print_inspection_report(result.written_files)

    print("\n" + "=" * 78)
    print(f"ESTADO FINAL DEL RUN: {result.status} (run_id={result.run_id})")
    print("=" * 78)
    if result.errors:
        print("Errores registrados:", json.dumps(result.errors, indent=2, ensure_ascii=False))
    if result.status == "FAILED":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
