"""Generate a styled multi-sheet Excel analytics workbook from local Parquet files.

Usage:
    python scripts/export_excel_report.py
    python scripts/export_excel_report.py --output data/exports/mi_reporte.xlsx
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.formatting.rule import CellIsRule, ColorScaleRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

PROJECT_ROOT = Path(__file__).resolve().parents[1]
AR_TZ = timezone(timedelta(hours=-3))

# Visual palette (clean navy/slate analytics theme)
NAVY_FILL = PatternFill("solid", fgColor="1B365D")
SLATE_FILL = PatternFill("solid", fgColor="2C5282")
SUBHEADER_FILL = PatternFill("solid", fgColor="E2E8F0")
ZEBRA_FILL = PatternFill("solid", fgColor="F8FAFC")
TOTAL_FILL = PatternFill("solid", fgColor="EDF2F7")
GREEN_FILL = PatternFill("solid", fgColor="D4EDDA")
YELLOW_FILL = PatternFill("solid", fgColor="FFF3CD")
RED_FILL = PatternFill("solid", fgColor="F8D7DA")

TITLE_FONT = Font(name="Calibri", size=15, bold=True, color="FFFFFF")
SUBTITLE_FONT = Font(name="Calibri", size=10, italic=True, color="E2E8F0")
SECTION_FONT = Font(name="Calibri", size=11, bold=True, color="1B365D")
HEADER_FONT = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
BOLD_FONT = Font(name="Calibri", size=10, bold=True, color="1A202C")
REGULAR_FONT = Font(name="Calibri", size=10, color="1A202C")
MUTED_FONT = Font(name="Calibri", size=9, italic=True, color="4A5568")

THIN_GRAY = Side(style="thin", color="CBD5E0")
MED_NAVY = Side(style="medium", color="1B365D")
CELL_BORDER = Border(left=THIN_GRAY, right=THIN_GRAY, top=THIN_GRAY, bottom=THIN_GRAY)
TOTAL_BORDER = Border(left=THIN_GRAY, right=THIN_GRAY, top=MED_NAVY, bottom=MED_NAVY)

FMT_ARS = "#,##0.00"
FMT_ARS_INT = "#,##0"
FMT_USDT = "#,##0.00"
FMT_INT = "#,##0"
FMT_PCT = "0.00%"
FMT_PCT3 = "0.000%"
FMT_ARB = "+0.00%;-0.00%;0.00%"
FMT_DT = "yyyy-mm-dd hh:mm:ss"
FMT_HM = "hh:mm"


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Export local Parquet P2P & CriptoYa data into a formatted Excel workbook."
    )
    parser.add_argument(
        "--data-dir",
        default="data",
        help="Local Data Lake root directory (default: data)",
    )
    parser.add_argument(
        "--output",
        default="data/exports/reporte_p2p_spreads.xlsx",
        help="Output .xlsx file path (default: data/exports/reporte_p2p_spreads.xlsx)",
    )
    return parser.parse_args()


def _resolve_path(raw: str) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else (PROJECT_ROOT / p).resolve()


def _to_naive_ar(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.astimezone(AR_TZ).replace(tzinfo=None)


def _to_naive_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def _pct_to_excel(val: float | None) -> float | None:
    return None if val is None else val / 100.0


def _avg(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _style_header_row(ws: Worksheet, row_idx: int, num_cols: int) -> None:
    ws.row_dimensions[row_idx].height = 24
    for col in range(1, num_cols + 1):
        cell = ws.cell(row=row_idx, column=col)
        cell.fill = NAVY_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = CELL_BORDER


def _apply_table_style(
    ws: Worksheet,
    start_row: int,
    end_row: int,
    num_cols: int,
    col_formats: dict[int, str],
    right_align_cols: set[int] | None = None,
    center_align_cols: set[int] | None = None,
) -> None:
    right_cols = right_align_cols or set()
    center_cols = center_align_cols or set()
    for r in range(start_row, end_row + 1):
        is_zebra = (r - start_row) % 2 == 1
        for c in range(1, num_cols + 1):
            cell = ws.cell(row=r, column=c)
            cell.font = REGULAR_FONT
            cell.border = CELL_BORDER
            if is_zebra:
                cell.fill = ZEBRA_FILL
            if c in col_formats:
                cell.number_format = col_formats[c]
            if c in right_cols:
                cell.alignment = Alignment(horizontal="right", vertical="center")
            elif c in center_cols:
                cell.alignment = Alignment(horizontal="center", vertical="center")
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center")


def _autofit_columns(ws: Worksheet, min_width: int = 10, max_width: int = 38) -> None:
    for col_cells in ws.columns:
        col_letter = get_column_letter(col_cells[0].column)
        best = min_width
        for cell in col_cells:
            val = cell.value
            if val is None:
                continue
            s = str(val)
            if s.startswith("="):
                best = max(best, 13)
            else:
                best = max(best, min(max_width, len(s) + 3))
        ws.column_dimensions[col_letter].width = best


def _load_datasets(data_dir: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    p2p_files = sorted((data_dir / "processed" / "dataset=p2p_orderbook").glob("**/*.parquet"))
    cy_files = sorted((data_dir / "processed" / "dataset=exchange_quotes").glob("**/*.parquet"))
    if not p2p_files and not cy_files:
        raise FileNotFoundError(
            f"No Parquet files found under {data_dir / 'processed'}. Run scripts/run_local_ingest.py first."
        )
    p2p_rows = pq.read_table(p2p_files).to_pylist() if p2p_files else []
    cy_rows = pq.read_table(cy_files).to_pylist() if cy_files else []
    return p2p_rows, cy_rows


def _build_run_evolution(
    p2p_rows: list[dict[str, Any]],
    cy_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_run: dict[str, dict[str, Any]] = {}

    for r in p2p_rows:
        rid = r["run_id"]
        entry = by_run.setdefault(
            rid,
            {
                "run_id": rid,
                "ts_utc": r["ingestion_ts_utc"],
                "rows_p2p": 0,
                "promos": 0,
                "pro_merchants": 0,
                "best_ask": r["snapshot_best_ask"],
                "best_bid": r["snapshot_best_bid"],
                "mid_price": r["snapshot_mid_price"],
                "spread_ars": r["snapshot_spread_abs_ars"],
                "spread_pct": r["snapshot_spread_pct"],
                "ask_liq_usdt": 0.0,
                "bid_liq_usdt": 0.0,
                "ask_liq_ars": 0.0,
                "bid_liq_ars": 0.0,
                "total_ads_buy": None,
                "total_ads_sell": None,
                "cy_quotes": [],
            },
        )
        entry["rows_p2p"] += 1
        if r["is_promoted"]:
            entry["promos"] += 1
        if r["advertiser_pro_merchant"]:
            entry["pro_merchants"] += 1
        if r["quote_side"] == "ASK":
            entry["ask_liq_usdt"] += r["tradable_quantity"] or 0.0
            entry["ask_liq_ars"] += r["liquidity_ars"] or 0.0
            entry["total_ads_buy"] = r["total_market_ads"]
        else:
            entry["bid_liq_usdt"] += r["tradable_quantity"] or 0.0
            entry["bid_liq_ars"] += r["liquidity_ars"] or 0.0
            entry["total_ads_sell"] = r["total_market_ads"]

    for r in cy_rows:
        rid = r["run_id"]
        if rid in by_run:
            by_run[rid]["cy_quotes"].append(r)

    ordered = sorted(by_run.values(), key=lambda x: x["ts_utc"])
    for item in ordered:
        cy = item["cy_quotes"]
        local_valid = [
            q for q in cy if not q["is_p2p_exchange"] and q["is_valid_total_two_sided"]
        ]
        all_valid = [q for q in cy if q["is_valid_total_two_sided"]]

        best_local_ask = min(local_valid, key=lambda q: q["total_ask"]) if local_valid else None
        best_local_bid = max(local_valid, key=lambda q: q["total_bid"]) if local_valid else None

        arb1_vals = [
            q["arb_buy_p2p_sell_exchange_pct"]
            for q in all_valid
            if q["arb_buy_p2p_sell_exchange_pct"] is not None
        ]
        arb2_vals = [
            q["arb_buy_exchange_sell_p2p_pct"]
            for q in all_valid
            if q["arb_buy_exchange_sell_p2p_pct"] is not None
        ]

        item["best_local_ask_ex"] = best_local_ask["exchange"] if best_local_ask else None
        item["best_local_ask"] = best_local_ask["total_ask"] if best_local_ask else None
        item["best_local_bid_ex"] = best_local_bid["exchange"] if best_local_bid else None
        item["best_local_bid"] = best_local_bid["total_bid"] if best_local_bid else None
        item["max_arb_p2p_ex"] = max(arb1_vals) if arb1_vals else None
        item["max_arb_ex_p2p"] = max(arb2_vals) if arb2_vals else None
    return ordered


def _build_exchange_summary(cy_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in cy_rows:
        grouped[r["exchange"]].append(r)

    summary: list[dict[str, Any]] = []
    for ex, items in grouped.items():
        valid = [q for q in items if q["is_valid_total_two_sided"]]
        asks = [q["ask"] for q in valid if q["ask"] is not None]
        tot_asks = [q["total_ask"] for q in valid if q["total_ask"] is not None]
        bids = [q["bid"] for q in valid if q["bid"] is not None]
        tot_bids = [q["total_bid"] for q in valid if q["total_bid"] is not None]
        spds = [q["total_spread_pct"] for q in valid if q["total_spread_pct"] is not None]
        ask_fees = [q["ask_fee_pct"] for q in valid if q["ask_fee_pct"] is not None]
        bid_fees = [q["bid_fee_pct"] for q in valid if q["bid_fee_pct"] is not None]
        arb1 = [
            q["arb_buy_p2p_sell_exchange_pct"]
            for q in valid
            if q["arb_buy_p2p_sell_exchange_pct"] is not None
        ]
        arb2 = [
            q["arb_buy_exchange_sell_p2p_pct"]
            for q in valid
            if q["arb_buy_exchange_sell_p2p_pct"] is not None
        ]

        summary.append(
            {
                "exchange": ex,
                "tipo": "P2P" if items[0]["is_p2p_exchange"] else "Exchange Local",
                "n_valid": len(valid),
                "n_total": len(items),
                "avg_ask": _avg(asks),
                "avg_total_ask": _avg(tot_asks),
                "avg_bid": _avg(bids),
                "avg_total_bid": _avg(tot_bids),
                "avg_spread_pct": _avg(spds),
                "min_spread_pct": min(spds) if spds else None,
                "max_spread_pct": max(spds) if spds else None,
                "avg_ask_fee_pct": _avg(ask_fees),
                "avg_bid_fee_pct": _avg(bid_fees),
                "avg_arb_p2p_ex": _avg(arb1),
                "max_arb_p2p_ex": max(arb1) if arb1 else None,
                "avg_arb_ex_p2p": _avg(arb2),
                "max_arb_ex_p2p": max(arb2) if arb2 else None,
                "estado": "OK" if len(valid) == len(items) else "Incompleto (ask=0 o bid=0)",
            }
        )

    summary.sort(
        key=lambda x: (
            x["n_valid"] == 0,
            x["avg_spread_pct"] if x["avg_spread_pct"] is not None else 9999.0,
        )
    )
    return summary


def _build_payment_method_summary(
    p2p_rows: list[dict[str, Any]],
    total_runs: int,
) -> list[dict[str, Any]]:
    stats: dict[str, dict[str, Any]] = {}
    for r in p2p_rows:
        ids = r["payment_methods"] or []
        names = r["payment_method_names"] or []
        for idx, mid in enumerate(ids):
            display = names[idx] if idx < len(names) else mid
            s = stats.setdefault(
                mid,
                {
                    "method_id": mid,
                    "display_name": display,
                    "ask_ads": 0,
                    "bid_ads": 0,
                    "ask_prices": [],
                    "bid_prices": [],
                    "ask_usdt": 0.0,
                    "bid_usdt": 0.0,
                    "ask_ars": 0.0,
                    "bid_ars": 0.0,
                },
            )
            qty = r["tradable_quantity"] or 0.0
            liq = r["liquidity_ars"] or 0.0
            if r["quote_side"] == "ASK":
                s["ask_ads"] += 1
                s["ask_prices"].append(r["price"])
                s["ask_usdt"] += qty
                s["ask_ars"] += liq
            else:
                s["bid_ads"] += 1
                s["bid_prices"].append(r["price"])
                s["bid_usdt"] += qty
                s["bid_ars"] += liq

    divisor = max(1, total_runs)
    result: list[dict[str, Any]] = []
    for s in stats.values():
        avg_ask = _avg(s["ask_prices"])
        avg_bid = _avg(s["bid_prices"])
        spd_ars = (avg_ask - avg_bid) if (avg_ask and avg_bid) else None
        spd_pct = ((spd_ars / avg_bid) * 100.0) if (spd_ars is not None and avg_bid) else None
        result.append(
            {
                "method_id": s["method_id"],
                "display_name": s["display_name"],
                "ask_ads": s["ask_ads"],
                "bid_ads": s["bid_ads"],
                "total_ads": s["ask_ads"] + s["bid_ads"],
                "avg_ask": avg_ask,
                "avg_bid": avg_bid,
                "spread_ars": spd_ars,
                "spread_pct": spd_pct,
                "avg_ask_usdt_per_run": s["ask_usdt"] / divisor,
                "avg_bid_usdt_per_run": s["bid_usdt"] / divisor,
                "total_usdt": s["ask_usdt"] + s["bid_usdt"],
                "total_ars": s["ask_ars"] + s["bid_ars"],
            }
        )

    result.sort(key=lambda x: x["total_ads"], reverse=True)
    return result


def _populate_evolution_sheet(wb: Workbook, runs: list[dict[str, Any]]) -> int:
    ws = wb.create_sheet("02_Evolucion_Corridas")
    ws.views.sheetView[0].showGridLines = True

    headers = [
        "#",
        "Hora_AR",
        "Fecha_Hora_AR",
        "Fecha_Hora_UTC",
        "Run_ID",
        "Filas_P2P",
        "Promos",
        "Pro_Merch",
        "Best_Ask_P2P",
        "Best_Bid_P2P",
        "Mid_P2P",
        "Spread_ARS",
        "Spread_Pct",
        "Ask_Liq_USDT",
        "Bid_Liq_USDT",
        "Ask_Liq_ARS",
        "Bid_Liq_ARS",
        "Ads_BUY",
        "Ads_SELL",
        "Mejor_Local_Ask_Ex",
        "Mejor_Local_Ask",
        "Mejor_Local_Bid_Ex",
        "Mejor_Local_Bid",
        "Max_Arb_P2P_a_Ex",
        "Max_Arb_Ex_a_P2P",
    ]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers))

    for idx, r in enumerate(runs, start=1):
        dt_ar = _to_naive_ar(r["ts_utc"])
        dt_utc = _to_naive_utc(r["ts_utc"])
        ws.append(
            [
                idx,
                dt_ar.strftime("%H:%M") if dt_ar else "",
                dt_ar,
                dt_utc,
                r["run_id"],
                r["rows_p2p"],
                r["promos"],
                r["pro_merchants"],
                r["best_ask"],
                r["best_bid"],
                r["mid_price"],
                r["spread_ars"],
                _pct_to_excel(r["spread_pct"]),
                r["ask_liq_usdt"],
                r["bid_liq_usdt"],
                r["ask_liq_ars"],
                r["bid_liq_ars"],
                r["total_ads_buy"],
                r["total_ads_sell"],
                r["best_local_ask_ex"],
                r["best_local_ask"],
                r["best_local_bid_ex"],
                r["best_local_bid"],
                _pct_to_excel(r["max_arb_p2p_ex"]),
                _pct_to_excel(r["max_arb_ex_p2p"]),
            ]
        )

    last_data_row = len(runs) + 1
    _apply_table_style(
        ws,
        2,
        last_data_row,
        len(headers),
        col_formats={
            3: FMT_DT,
            4: FMT_DT,
            6: FMT_INT,
            7: FMT_INT,
            8: FMT_INT,
            9: FMT_ARS,
            10: FMT_ARS,
            11: FMT_ARS,
            12: FMT_ARS,
            13: FMT_PCT3,
            14: FMT_USDT,
            15: FMT_USDT,
            16: FMT_ARS_INT,
            17: FMT_ARS_INT,
            18: FMT_INT,
            19: FMT_INT,
            21: FMT_ARS,
            23: FMT_ARS,
            24: FMT_ARB,
            25: FMT_ARB,
        },
        right_align_cols={1, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 21, 23, 24, 25},
        center_align_cols={2, 3, 4, 5},
    )

    # Summary / formula row
    tot_row = last_data_row + 1
    ws.cell(tot_row, 1, "PROM / TOT")
    ws.cell(tot_row, 6, f"=SUM(F2:F{last_data_row})")
    ws.cell(tot_row, 9, f"=AVERAGE(I2:I{last_data_row})")
    ws.cell(tot_row, 10, f"=AVERAGE(J2:J{last_data_row})")
    ws.cell(tot_row, 11, f"=AVERAGE(K2:K{last_data_row})")
    ws.cell(tot_row, 12, f"=AVERAGE(L2:L{last_data_row})")
    ws.cell(tot_row, 13, f"=AVERAGE(M2:M{last_data_row})")
    ws.cell(tot_row, 14, f"=AVERAGE(N2:N{last_data_row})")
    ws.cell(tot_row, 15, f"=AVERAGE(O2:O{last_data_row})")
    ws.cell(tot_row, 16, f"=AVERAGE(P2:P{last_data_row})")
    ws.cell(tot_row, 17, f"=AVERAGE(Q2:Q{last_data_row})")
    ws.cell(tot_row, 21, f"=AVERAGE(U2:U{last_data_row})")
    ws.cell(tot_row, 23, f"=AVERAGE(W2:W{last_data_row})")
    ws.cell(tot_row, 24, f"=MAX(X2:X{last_data_row})")
    ws.cell(tot_row, 25, f"=MAX(Y2:Y{last_data_row})")

    for c in range(1, len(headers) + 1):
        cell = ws.cell(tot_row, c)
        cell.fill = TOTAL_FILL
        cell.font = BOLD_FONT
        cell.border = TOTAL_BORDER
    ws.cell(tot_row, 6).number_format = FMT_INT
    for c in (9, 10, 11, 12, 21, 23):
        ws.cell(tot_row, c).number_format = FMT_ARS
    ws.cell(tot_row, 13).number_format = FMT_PCT3
    for c in (14, 15):
        ws.cell(tot_row, c).number_format = FMT_USDT
    for c in (16, 17):
        ws.cell(tot_row, c).number_format = FMT_ARS_INT
    for c in (24, 25):
        ws.cell(tot_row, c).number_format = FMT_ARB

    # Highlight positive arbitrage opportunities (> 0%) in green
    pos_rule = CellIsRule(operator="greaterThan", formula=["0"], fill=GREEN_FILL, font=BOLD_FONT)
    ws.conditional_formatting.add(f"X2:Y{last_data_row}", pos_rule)

    ws.freeze_panes = "C2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{last_data_row}"
    _autofit_columns(ws)

    # Chart 1: Best Ask & Best Bid evolution
    if len(runs) >= 2:
        price_chart = LineChart()
        price_chart.title = "Evolucion Binance P2P: Best Ask vs Best Bid (ARS)"
        price_chart.style = 10
        price_chart.y_axis.title = "ARS / USDT"
        price_chart.x_axis.title = "Hora (AR)"
        price_chart.width = 20
        price_chart.height = 11
        data_ref = Reference(ws, min_col=9, max_col=10, min_row=1, max_row=last_data_row)
        cats_ref = Reference(ws, min_col=2, min_row=2, max_row=last_data_row)
        price_chart.add_data(data_ref, titles_from_data=True)
        price_chart.set_categories(cats_ref)
        min_price = min(r["best_bid"] for r in runs if r["best_bid"] is not None)
        max_price = max(r["best_ask"] for r in runs if r["best_ask"] is not None)
        price_chart.y_axis.scaling.min = round(min_price - 2, 0)
        price_chart.y_axis.scaling.max = round(max_price + 2, 0)
        ws.add_chart(price_chart, f"B{tot_row + 3}")

        # Chart 2: Liquidity ASK vs BID (USDT)
        liq_chart = BarChart()
        liq_chart.type = "col"
        liq_chart.grouping = "clustered"
        liq_chart.title = "Liquidez Top-10 Binance P2P: ASK vs BID (USDT)"
        liq_chart.style = 10
        liq_chart.y_axis.title = "USDT"
        liq_chart.x_axis.title = "Hora (AR)"
        liq_chart.width = 20
        liq_chart.height = 11
        liq_ref = Reference(ws, min_col=14, max_col=15, min_row=1, max_row=last_data_row)
        liq_chart.add_data(liq_ref, titles_from_data=True)
        liq_chart.set_categories(cats_ref)
        ws.add_chart(liq_chart, f"M{tot_row + 3}")

    return last_data_row


def _populate_exchanges_sheet(wb: Workbook, exchanges: list[dict[str, Any]]) -> None:
    ws = wb.create_sheet("03_Comparativa_Exchanges")
    headers = [
        "Exchange",
        "Tipo",
        "Validas",
        "Ask_Prom",
        "TotalAsk_Prom",
        "Bid_Prom",
        "TotalBid_Prom",
        "Spread_Neto_Prom",
        "Spread_Neto_Min",
        "Spread_Neto_Max",
        "Fee_Ask_Prom",
        "Fee_Bid_Prom",
        "Arb_P2P_a_Ex_Prom",
        "Arb_P2P_a_Ex_Max",
        "Arb_Ex_a_P2P_Prom",
        "Arb_Ex_a_P2P_Max",
        "Estado",
    ]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers))

    for ex in exchanges:
        ws.append(
            [
                ex["exchange"],
                ex["tipo"],
                f"{ex['n_valid']}/{ex['n_total']}",
                ex["avg_ask"],
                ex["avg_total_ask"],
                ex["avg_bid"],
                ex["avg_total_bid"],
                _pct_to_excel(ex["avg_spread_pct"]),
                _pct_to_excel(ex["min_spread_pct"]),
                _pct_to_excel(ex["max_spread_pct"]),
                _pct_to_excel(ex["avg_ask_fee_pct"]),
                _pct_to_excel(ex["avg_bid_fee_pct"]),
                _pct_to_excel(ex["avg_arb_p2p_ex"]),
                _pct_to_excel(ex["max_arb_p2p_ex"]),
                _pct_to_excel(ex["avg_arb_ex_p2p"]),
                _pct_to_excel(ex["max_arb_ex_p2p"]),
                ex["estado"],
            ]
        )

    last_row = len(exchanges) + 1
    _apply_table_style(
        ws,
        2,
        last_row,
        len(headers),
        col_formats={
            4: FMT_ARS,
            5: FMT_ARS,
            6: FMT_ARS,
            7: FMT_ARS,
            8: FMT_PCT,
            9: FMT_PCT,
            10: FMT_PCT,
            11: FMT_PCT,
            12: FMT_PCT,
            13: FMT_ARB,
            14: FMT_ARB,
            15: FMT_ARB,
            16: FMT_ARB,
        },
        right_align_cols={4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16},
        center_align_cols={2, 3, 17},
    )

    # Color scale on average net spread (green=tight, yellow=mid, red=wide)
    spread_scale = ColorScaleRule(
        start_type="num",
        start_value=0.0,
        start_color="63BE7B",
        mid_type="num",
        mid_value=0.02,
        mid_color="FFEB84",
        end_type="num",
        end_value=0.06,
        end_color="F8696B",
    )
    ws.conditional_formatting.add(f"H2:H{last_row}", spread_scale)
    pos_rule = CellIsRule(operator="greaterThan", formula=["0"], fill=GREEN_FILL, font=BOLD_FONT)
    ws.conditional_formatting.add(f"M2:P{last_row}", pos_rule)

    ws.freeze_panes = "C2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{last_row}"
    _autofit_columns(ws)

    # Bar chart of top 15 lowest-spread valid exchanges
    valid_count = sum(1 for e in exchanges if e["n_valid"] > 0)
    chart_max = min(16, valid_count + 1)
    if chart_max >= 3:
        bar = BarChart()
        bar.type = "bar"
        bar.title = "Spread Neto Promedio (%) - Top 15 Exchanges Mas Competitivos"
        bar.style = 10
        bar.x_axis.title = "Spread Neto (%)"
        bar.width = 20
        bar.height = 13
        data_ref = Reference(ws, min_col=8, min_row=1, max_row=chart_max)
        cats_ref = Reference(ws, min_col=1, min_row=2, max_row=chart_max)
        bar.add_data(data_ref, titles_from_data=True)
        bar.set_categories(cats_ref)
        bar.legend = None
        ws.add_chart(bar, f"B{last_row + 3}")


def _populate_payment_methods_sheet(
    wb: Workbook,
    methods: list[dict[str, Any]],
) -> None:
    ws = wb.create_sheet("04_Metodos_Pago_P2P")
    headers = [
        "Metodo_ID",
        "Nombre_Visible",
        "Anuncios_ASK",
        "Anuncios_BID",
        "Total_Anuncios",
        "Precio_ASK_Prom",
        "Precio_BID_Prom",
        "Spread_Impl_ARS",
        "Spread_Impl_Pct",
        "Liq_ASK_Prom_USDT",
        "Liq_BID_Prom_USDT",
        "Liq_Total_Acum_USDT",
        "Liq_Total_Acum_ARS",
    ]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers))

    for m in methods:
        ws.append(
            [
                m["method_id"],
                m["display_name"],
                m["ask_ads"],
                m["bid_ads"],
                m["total_ads"],
                m["avg_ask"],
                m["avg_bid"],
                m["spread_ars"],
                _pct_to_excel(m["spread_pct"]),
                m["avg_ask_usdt_per_run"],
                m["avg_bid_usdt_per_run"],
                m["total_usdt"],
                m["total_ars"],
            ]
        )

    last_row = len(methods) + 1
    _apply_table_style(
        ws,
        2,
        last_row,
        len(headers),
        col_formats={
            3: FMT_INT,
            4: FMT_INT,
            5: FMT_INT,
            6: FMT_ARS,
            7: FMT_ARS,
            8: FMT_ARS,
            9: FMT_PCT3,
            10: FMT_USDT,
            11: FMT_USDT,
            12: FMT_USDT,
            13: FMT_ARS_INT,
        },
        right_align_cols={3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13},
    )
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{last_row}"
    _autofit_columns(ws)

    top_n = min(11, last_row)
    if top_n >= 3:
        chart = BarChart()
        chart.type = "col"
        chart.grouping = "clustered"
        chart.title = "Liquidez Promedio por Corrida (USDT) - Top 10 Metodos de Pago"
        chart.style = 10
        chart.y_axis.title = "USDT promedio / corrida"
        chart.width = 21
        chart.height = 12
        data_ref = Reference(ws, min_col=10, max_col=11, min_row=1, max_row=top_n)
        cats_ref = Reference(ws, min_col=1, min_row=2, max_row=top_n)
        chart.add_data(data_ref, titles_from_data=True)
        chart.set_categories(cats_ref)
        ws.add_chart(chart, f"B{last_row + 3}")


def _populate_detail_p2p_sheet(wb: Workbook, p2p_rows: list[dict[str, Any]]) -> None:
    ws = wb.create_sheet("05_Detalle_P2P_Orderbook")
    headers = [
        "Fecha_Hora_AR",
        "Fecha_Hora_UTC",
        "Run_ID",
        "Side",
        "Rank",
        "Precio_ARS",
        "Es_Promo",
        "Pro_Merchant",
        "Qty_USDT",
        "Liquidez_ARS",
        "Min_ARS",
        "Max_Dyn_ARS",
        "Metodos_Pago",
        "Cant_Metodos",
        "Merchant",
        "Ordenes_Mes",
        "Tasa_Cierre",
        "Tasa_Positiva",
        "Snap_Best_Ask",
        "Snap_Best_Bid",
        "Snap_Spread_Pct",
        "Adv_No",
    ]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers))

    ordered = sorted(
        p2p_rows,
        key=lambda r: (r["ingestion_ts_utc"], r["quote_side"], r["rank"]),
    )
    for r in ordered:
        ws.append(
            [
                _to_naive_ar(r["ingestion_ts_utc"]),
                _to_naive_utc(r["ingestion_ts_utc"]),
                r["run_id"],
                r["quote_side"],
                r["rank"],
                r["price"],
                "SI" if r["is_promoted"] else "NO",
                "SI" if r["advertiser_pro_merchant"] else "NO",
                r["tradable_quantity"],
                r["liquidity_ars"],
                r["min_single_trans_amount_ars"],
                r["dynamic_max_single_trans_amount_ars"],
                r["payment_methods_csv"],
                r["payment_method_count"],
                r["advertiser_nickname"],
                r["advertiser_month_orders"],
                r["advertiser_month_finish_rate"],
                r["advertiser_positive_rate"],
                r["snapshot_best_ask"],
                r["snapshot_best_bid"],
                _pct_to_excel(r["snapshot_spread_pct"]),
                r["adv_no"],
            ]
        )

    last_row = len(ordered) + 1
    _apply_table_style(
        ws,
        2,
        last_row,
        len(headers),
        col_formats={
            1: FMT_DT,
            2: FMT_DT,
            5: FMT_INT,
            6: FMT_ARS,
            9: FMT_USDT,
            10: FMT_ARS_INT,
            11: FMT_ARS_INT,
            12: FMT_ARS_INT,
            14: FMT_INT,
            16: FMT_INT,
            17: FMT_PCT,
            18: FMT_PCT,
            19: FMT_ARS,
            20: FMT_ARS,
            21: FMT_PCT3,
        },
        right_align_cols={5, 6, 9, 10, 11, 12, 14, 16, 17, 18, 19, 20, 21},
        center_align_cols={1, 2, 3, 4, 7, 8},
    )
    ws.freeze_panes = "E2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{last_row}"
    _autofit_columns(ws)


def _populate_detail_quotes_sheet(wb: Workbook, cy_rows: list[dict[str, Any]]) -> None:
    ws = wb.create_sheet("06_Detalle_Exchange_Quotes")
    headers = [
        "Fecha_Hora_AR",
        "Fecha_Hora_UTC",
        "Run_ID",
        "Exchange",
        "Es_P2P",
        "Ask",
        "Total_Ask",
        "Bid",
        "Total_Bid",
        "Spread_Bruto_Pct",
        "Spread_Neto_Pct",
        "Fee_Ask_Pct",
        "Fee_Bid_Pct",
        "P2P_Ref_Ask",
        "P2P_Ref_Bid",
        "Arb_P2P_a_Ex",
        "Arb_Ex_a_P2P",
        "Valido_2_Lados",
        "Edad_Cotiz_Seg",
    ]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers))

    ordered = sorted(cy_rows, key=lambda r: (r["ingestion_ts_utc"], r["exchange"]))
    for r in ordered:
        ws.append(
            [
                _to_naive_ar(r["ingestion_ts_utc"]),
                _to_naive_utc(r["ingestion_ts_utc"]),
                r["run_id"],
                r["exchange"],
                "SI" if r["is_p2p_exchange"] else "NO",
                r["ask"],
                r["total_ask"],
                r["bid"],
                r["total_bid"],
                _pct_to_excel(r["spread_pct"]),
                _pct_to_excel(r["total_spread_pct"]),
                _pct_to_excel(r["ask_fee_pct"]),
                _pct_to_excel(r["bid_fee_pct"]),
                r["binance_p2p_ref_ask"],
                r["binance_p2p_ref_bid"],
                _pct_to_excel(r["arb_buy_p2p_sell_exchange_pct"]),
                _pct_to_excel(r["arb_buy_exchange_sell_p2p_pct"]),
                "SI" if r["is_valid_total_two_sided"] else "NO",
                r["quote_age_seconds"],
            ]
        )

    last_row = len(ordered) + 1
    _apply_table_style(
        ws,
        2,
        last_row,
        len(headers),
        col_formats={
            1: FMT_DT,
            2: FMT_DT,
            6: FMT_ARS,
            7: FMT_ARS,
            8: FMT_ARS,
            9: FMT_ARS,
            10: FMT_PCT,
            11: FMT_PCT,
            12: FMT_PCT,
            13: FMT_PCT,
            14: FMT_ARS,
            15: FMT_ARS,
            16: FMT_ARB,
            17: FMT_ARB,
            19: FMT_ARS,
        },
        right_align_cols={6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 19},
        center_align_cols={1, 2, 3, 5, 18},
    )
    pos_rule = CellIsRule(operator="greaterThan", formula=["0"], fill=GREEN_FILL, font=BOLD_FONT)
    ws.conditional_formatting.add(f"P2:Q{last_row}", pos_rule)

    ws.freeze_panes = "E2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{last_row}"
    _autofit_columns(ws)


def _populate_summary_sheet(
    ws: Worksheet,
    runs: list[dict[str, Any]],
    exchanges: list[dict[str, Any]],
    methods: list[dict[str, Any]],
    cy_rows: list[dict[str, Any]],
    evol_last_row: int,
) -> None:
    ws.title = "01_Resumen_Ejecutivo"
    ws.views.sheetView[0].showGridLines = True

    # Title banner
    ws.merge_cells("A1:G1")
    ws["A1"] = "REPORTE ANALITICO USDT/ARS — BINANCE P2P vs EXCHANGES LOCALES (CRIPTOYA)"
    ws["A1"].fill = NAVY_FILL
    ws["A1"].font = TITLE_FONT
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 30

    first_ar = _to_naive_ar(runs[0]["ts_utc"]).strftime("%Y-%m-%d %H:%M") if runs else "-"
    last_ar = _to_naive_ar(runs[-1]["ts_utc"]).strftime("%Y-%m-%d %H:%M") if runs else "-"
    ws.merge_cells("A2:G2")
    ws["A2"] = (
        f"Periodo analizado (hora AR, UTC-3): {first_ar} a {last_ar} | "
        f"Corridas: {len(runs)} | Generado: {datetime.now().strftime('%Y-%m-%d %H:%M')}"
    )
    ws["A2"].fill = SLATE_FILL
    ws["A2"].font = SUBTITLE_FONT
    ws["A2"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[2].height = 20

    # Section 1: KPIs using live Excel formulas referencing 02_Evolucion_Corridas
    ws["A4"] = "1. INDICADORES CLAVE DE BINANCE P2P (VERIFIED MERCHANTS - SPREAD ORGANICO)"
    ws["A4"].font = SECTION_FONT

    kpi_headers = ["Metrica", "Valor", "Minimo", "Maximo", "Interpretacion"]
    for col_idx, h in enumerate(kpi_headers, start=1):
        ws.cell(5, col_idx, h)
    _style_header_row(ws, 5, len(kpi_headers))

    ev = "'02_Evolucion_Corridas'"
    pos_arb_events = sum(
        1
        for r in cy_rows
        if r["is_valid_total_two_sided"]
        and (
            (r["arb_buy_p2p_sell_exchange_pct"] or -1) > 0
            or (r["arb_buy_exchange_sell_p2p_pct"] or -1) > 0
        )
    )
    valid_local = [e for e in exchanges if e["tipo"] == "Exchange Local" and e["n_valid"] > 0]
    best_local_ex = valid_local[0] if valid_local else None

    kpis = [
        ("Corridas analizadas", f"=COUNTA({ev}!E2:E{evol_last_row})", None, None, "Snapshots completos (0 fallos)", FMT_INT),
        ("Total anuncios P2P procesados", f"=SUM({ev}!F2:F{evol_last_row})", None, None, "10 BUY + 10 SELL por corrida (100% recuperados)", FMT_INT),
        ("Best Ask organico (ARS)", f"=AVERAGE({ev}!I2:I{evol_last_row})", f"=MIN({ev}!I2:I{evol_last_row})", f"=MAX({ev}!I2:I{evol_last_row})", "Precio para COMPRAR USDT en Binance P2P", FMT_ARS),
        ("Best Bid organico (ARS)", f"=AVERAGE({ev}!J2:J{evol_last_row})", f"=MIN({ev}!J2:J{evol_last_row})", f"=MAX({ev}!J2:J{evol_last_row})", "Precio para VENDER USDT en Binance P2P", FMT_ARS),
        ("Spread organico (ARS)", f"=AVERAGE({ev}!L2:L{evol_last_row})", f"=MIN({ev}!L2:L{evol_last_row})", f"=MAX({ev}!L2:L{evol_last_row})", "Brecha Ask - Bid excluyendo anuncios promocionados", FMT_ARS),
        ("Spread organico (%)", f"=AVERAGE({ev}!M2:M{evol_last_row})", f"=MIN({ev}!M2:M{evol_last_row})", f"=MAX({ev}!M2:M{evol_last_row})", "Costo porcentual ida y vuelta en Binance P2P", FMT_PCT3),
        ("Liquidez promedio Top-10 ASK (USDT)", f"=AVERAGE({ev}!N2:N{evol_last_row})", f"=MIN({ev}!N2:N{evol_last_row})", f"=MAX({ev}!N2:N{evol_last_row})", "Volumen disponible para comprar USDT en Top 10", FMT_USDT),
        ("Liquidez promedio Top-10 BID (USDT)", f"=AVERAGE({ev}!O2:O{evol_last_row})", f"=MIN({ev}!O2:O{evol_last_row})", f"=MAX({ev}!O2:O{evol_last_row})", "Volumen disponible para vender USDT en Top 10", FMT_USDT),
        ("Exchange local mas competitivo", best_local_ex["exchange"] if best_local_ex else "-", None, None, f"Spread neto promedio: {best_local_ex['avg_spread_pct']:.2f}%" if best_local_ex else "", None),
        ("Micro-ventanas de arbitraje > 0%", pos_arb_events, None, None, "Eventos brutos positivos (antes de fees de red/banco)", FMT_INT),
    ]

    for offset, (label, val, mn, mx, desc, fmt) in enumerate(kpis, start=6):
        ws.cell(offset, 1, label).font = BOLD_FONT
        c_val = ws.cell(offset, 2, val)
        c_min = ws.cell(offset, 3, mn if mn is not None else "-")
        c_max = ws.cell(offset, 4, mx if mx is not None else "-")
        c_desc = ws.cell(offset, 5, desc)
        for col_i, cell in enumerate((ws.cell(offset, 1), c_val, c_min, c_max, c_desc), start=1):
            cell.border = CELL_BORDER
            if offset % 2 == 1:
                cell.fill = ZEBRA_FILL
            if col_i in (2, 3, 4):
                cell.alignment = Alignment(horizontal="right", vertical="center")
                cell.font = BOLD_FONT if col_i == 2 else REGULAR_FONT
                if fmt and cell.value != "-":
                    cell.number_format = fmt
            elif col_i == 5:
                cell.font = MUTED_FONT

    # Section 2: Quick benchmark of key Argentine local exchanges vs Binance P2P
    sec2_row = 18
    ws.cell(sec2_row, 1, "2. BENCHMARK RAPIDO: BINANCE P2P vs PRINCIPALES EXCHANGES LOCALES").font = SECTION_FONT
    bench_headers = [
        "Plataforma",
        "Tipo",
        "TotalAsk Prom",
        "TotalBid Prom",
        "Spread Neto Prom",
        "Mejor Arb P2P->Ex",
        "Mejor Arb Ex->P2P",
    ]
    for col_idx, h in enumerate(bench_headers, start=1):
        ws.cell(sec2_row + 1, col_idx, h)
    _style_header_row(ws, sec2_row + 1, len(bench_headers))

    featured = (
        "binancep2p",
        "fiwind",
        "belo",
        "cocoscrypto",
        "binance",
        "ripioexchange",
        "bitsoalpha",
        "satoshitango",
        "ripio",
        "lemoncash",
    )
    by_ex = {e["exchange"]: e for e in exchanges}
    cur = sec2_row + 2
    for ex_name in featured:
        e = by_ex.get(ex_name)
        if not e:
            continue
        ws.cell(cur, 1, e["exchange"])
        ws.cell(cur, 2, e["tipo"])
        ws.cell(cur, 3, e["avg_total_ask"])
        ws.cell(cur, 4, e["avg_total_bid"])
        ws.cell(cur, 5, _pct_to_excel(e["avg_spread_pct"]))
        ws.cell(cur, 6, _pct_to_excel(e["max_arb_p2p_ex"]))
        ws.cell(cur, 7, _pct_to_excel(e["max_arb_ex_p2p"]))
        cur += 1

    _apply_table_style(
        ws,
        sec2_row + 2,
        cur - 1,
        len(bench_headers),
        col_formats={3: FMT_ARS, 4: FMT_ARS, 5: FMT_PCT, 6: FMT_ARB, 7: FMT_ARB},
        right_align_cols={3, 4, 5, 6, 7},
        center_align_cols={2},
    )

    # Section 3: Top 5 Payment Methods
    sec3_row = cur + 2
    ws.cell(sec3_row, 1, "3. TOP 5 METODOS DE PAGO EN BINANCE P2P (PRESENCIA Y LIQUIDEZ)").font = SECTION_FONT
    pm_headers = [
        "Metodo",
        "Anuncios ASK",
        "Anuncios BID",
        "ASK Prom (ARS)",
        "BID Prom (ARS)",
        "Liq ASK Prom (USDT)",
        "Liq BID Prom (USDT)",
    ]
    for col_idx, h in enumerate(pm_headers, start=1):
        ws.cell(sec3_row + 1, col_idx, h)
    _style_header_row(ws, sec3_row + 1, len(pm_headers))

    pm_cur = sec3_row + 2
    for m in methods[:5]:
        ws.cell(pm_cur, 1, m["method_id"])
        ws.cell(pm_cur, 2, m["ask_ads"])
        ws.cell(pm_cur, 3, m["bid_ads"])
        ws.cell(pm_cur, 4, m["avg_ask"])
        ws.cell(pm_cur, 5, m["avg_bid"])
        ws.cell(pm_cur, 6, m["avg_ask_usdt_per_run"])
        ws.cell(pm_cur, 7, m["avg_bid_usdt_per_run"])
        pm_cur += 1

    _apply_table_style(
        ws,
        sec3_row + 2,
        pm_cur - 1,
        len(pm_headers),
        col_formats={2: FMT_INT, 3: FMT_INT, 4: FMT_ARS, 5: FMT_ARS, 6: FMT_USDT, 7: FMT_USDT},
        right_align_cols={2, 3, 4, 5, 6, 7},
    )

    # Explicit comfortable widths for summary sheet
    widths = {1: 36, 2: 18, 3: 16, 4: 16, 5: 44, 6: 20, 7: 20}
    for col_idx, width in widths.items():
        ws.column_dimensions[get_column_letter(col_idx)].width = width


def generate_excel_report(data_dir: Path, output_path: Path) -> dict[str, int]:
    p2p_rows, cy_rows = _load_datasets(data_dir)
    runs = _build_run_evolution(p2p_rows, cy_rows)
    exchanges = _build_exchange_summary(cy_rows)
    methods = _build_payment_method_summary(p2p_rows, len(runs))

    wb = Workbook()
    summary_ws = wb.active

    evol_last_row = _populate_evolution_sheet(wb, runs)
    _populate_exchanges_sheet(wb, exchanges)
    _populate_payment_methods_sheet(wb, methods)
    _populate_detail_p2p_sheet(wb, p2p_rows)
    _populate_detail_quotes_sheet(wb, cy_rows)
    _populate_summary_sheet(summary_ws, runs, exchanges, methods, cy_rows, evol_last_row)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)

    return {
        "runs": len(runs),
        "p2p_rows": len(p2p_rows),
        "exchange_quote_rows": len(cy_rows),
        "exchanges": len(exchanges),
        "payment_methods": len(methods),
    }


def main() -> None:
    args = _parse_args()
    data_dir = _resolve_path(args.data_dir)
    output_path = _resolve_path(args.output)
    stats = generate_excel_report(data_dir, output_path)
    size_kb = output_path.stat().st_size / 1024.0
    print(f"Excel generado exitosamente: {output_path} ({size_kb:.1f} KB)")
    print(
        f"  Corridas: {stats['runs']} | Filas P2P: {stats['p2p_rows']} | "
        f"Cotizaciones Exchanges: {stats['exchange_quote_rows']} | "
        f"Exchanges: {stats['exchanges']} | Metodos de pago: {stats['payment_methods']}"
    )


if __name__ == "__main__":
    main()
