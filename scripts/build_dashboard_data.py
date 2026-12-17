"""Aggregate processed Parquet snapshots into the Gold JSON payload for web/index.html.

Domain rule:
  - Only ASK-side (advertisers selling USDT, escrowed by Binance) represents real,
    verifiable USDT liquidity. BID-side quantities are declarative fiat intent and
    are excluded from liquidity totals and payment-method depth rankings.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import mean
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
WEB_DIR = PROJECT_ROOT / "web"
ART_TZ = timezone(timedelta(hours=-3))

PAYMENT_LABELS: dict[str, str] = {
    "MercadoPagoNew": "Mercado Pago",
    "MercadoPago": "Mercado Pago",
    "LemonCash": "Lemon Cash",
    "BankArgentina": "Transferencia Bancaria",
    "BANK": "Transferencia Bancaria",
    "NaranjaX": "Naranja X",
    "UalaNew": "Ualá",
    "BancoBrubankNew": "Brubank",
    "Fiwind": "Fiwind",
    "personalpay": "Personal Pay",
    "Beloapp": "Belo",
    "bancogalicia": "Banco Galicia",
    "bnaplus": "BNA+",
    "SantanderArgentina": "Santander",
    "Prex": "Prex",
    "Reba": "Reba",
    "Modo": "MODO",
    "BBVAArgentina": "BBVA",
    "BancoMacro": "Banco Macro",
}

EXCHANGE_LABELS: dict[str, str] = {
    "binance": "Binance Spot",
    "binancep2p": "Binance P2P",
    "bybit": "Bybit Spot",
    "bybitp2p": "Bybit P2P",
    "bitgetp2p": "Bitget P2P",
    "bingxp2p": "BingX P2P",
    "kucoinp2p": "KuCoin P2P",
    "okxp2p": "OKX P2P",
    "okexp2p": "OKX P2P",
    "eldoradop2p": "El Dorado P2P",
    "lemoncash": "Lemon",
    "lemoncashp2p": "Lemon P2P",
    "fiwind": "Fiwind",
    "belo": "Belo",
    "ripio": "Ripio",
    "ripiotrade": "Ripio Trade",
    "buenbit": "Buenbit",
    "letsbit": "Let'sBit",
    "cocoscrypto": "Cocos Crypto",
    "astropay": "AstroPay",
    "bitsoalpha": "Bitso Alpha",
    "satoshitango": "SatoshiTango",
    "tiendacrypto": "TiendaCrypto",
    "cryptomktpro": "CryptoMKT Pro",
    "decrypto": "Decrypto",
    "vibrant": "Vibrant",
    "trubit": "TruBit",
    "saldo": "Saldo",
    "airtm": "AirTM",
    "paydece": "Paydece",
    "pluscrypto": "PlusCrypto",
    "caipi": "Caipi",
    "latamex": "Latamex",
    "xapo": "Xapo",
}

MONTHS_ES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")


def fmt_date_es(dt: datetime, include_year: bool = False) -> str:
    mon = MONTHS_ES[dt.month - 1]
    if include_year:
        return f"{dt.day:02d} {mon} {dt.year}, {dt.strftime('%H:%M')} ART"
    return f"{dt.day:02d} {mon} {dt.strftime('%H:%M')}"


def pretty_payment(code: str) -> str:
    return PAYMENT_LABELS.get(code, code.replace("New", "").replace("Argentina", "").strip())


def pretty_exchange(code: str) -> str:
    return EXCHANGE_LABELS.get(code.lower(), code.capitalize())


def load_parquet_dataset(dataset: str) -> list[dict[str, Any]]:
    base = PROCESSED_DIR / f"dataset={dataset}"
    files = sorted(base.rglob("*.parquet"))
    if not files:
        raise FileNotFoundError(f"No Parquet files found under {base}")
    table = pa.concat_tables([pq.read_table(f) for f in files])
    return table.to_pylist()


def build_payload() -> dict[str, Any]:
    p2p_rows = load_parquet_dataset("p2p_orderbook")
    eq_rows = load_parquet_dataset("exchange_quotes")

    p2p_by_run: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in p2p_rows:
        p2p_by_run[r["run_id"]].append(r)

    eq_by_run: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in eq_rows:
        eq_by_run[r["run_id"]].append(r)

    runs_meta: list[tuple[datetime, str]] = []
    for run_id, rows in p2p_by_run.items():
        runs_meta.append((rows[0]["ingestion_ts_utc"], run_id))
    runs_meta.sort(key=lambda x: x[0])

    timeseries: list[dict[str, Any]] = []
    for ts_utc, run_id in runs_meta:
        rows = p2p_by_run[run_id]
        eqs = eq_by_run.get(run_id, [])
        spot_row = next((e for e in eqs if e["exchange"] == "binance"), None)

        ts_art = ts_utc.astimezone(ART_TZ)
        best_ask = rows[0]["snapshot_best_ask"]
        best_bid = rows[0]["snapshot_best_bid"]
        mid_price = rows[0]["snapshot_mid_price"]
        spread_abs = rows[0]["snapshot_spread_abs_ars"]
        spread_pct = rows[0]["snapshot_spread_pct"]

        # Real verified liquidity: organic ASK-side (escrowed USDT offered for sale)
        ask_organic = [r for r in rows if r["quote_side"] == "ASK" and not r.get("is_promoted")]
        ask_liq_usdt = round(sum((r["tradable_quantity"] or 0.0) for r in ask_organic), 2)
        ask_liq_ars = round(sum((r["liquidity_ars"] or 0.0) for r in ask_organic), 2)
        ask_ads_count = len(ask_organic)

        spot_ask = round(spot_row["ask"], 2) if spot_row and spot_row.get("ask") else None
        spot_bid = round(spot_row["bid"], 2) if spot_row and spot_row.get("bid") else None
        spot_mid = (
            round((spot_ask + spot_bid) / 2, 2)
            if spot_ask is not None and spot_bid is not None
            else None
        )
        p2p_vs_spot_pct = (
            round(((mid_price - spot_mid) / spot_mid) * 100, 3)
            if mid_price and spot_mid
            else None
        )

        timeseries.append(
            {
                "ts_utc": ts_utc.isoformat(),
                "ts_art": ts_art.strftime("%Y-%m-%d %H:%M"),
                "label": ts_art.strftime("%H:%M"),
                "date_label": fmt_date_es(ts_art),
                "best_ask": round(best_ask, 2) if best_ask is not None else None,
                "best_bid": round(best_bid, 2) if best_bid is not None else None,
                "mid_price": round(mid_price, 2) if mid_price is not None else None,
                "spread_abs_ars": round(spread_abs, 2) if spread_abs is not None else None,
                "spread_pct": round(spread_pct, 3) if spread_pct is not None else None,
                "ask_liq_usdt": ask_liq_usdt,
                "ask_liq_ars": ask_liq_ars,
                "ask_ads_count": ask_ads_count,
                "spot_ask": spot_ask,
                "spot_bid": spot_bid,
                "spot_mid": spot_mid,
                "p2p_vs_spot_pct": p2p_vs_spot_pct,
            }
        )

    latest = timeseries[-1]
    first = timeseries[0]
    spreads = [p["spread_pct"] for p in timeseries if p["spread_pct"] is not None]
    ask_liqs = [p["ask_liq_usdt"] for p in timeseries]
    mid_change_pct = (
        round(((latest["mid_price"] - first["mid_price"]) / first["mid_price"]) * 100, 2)
        if latest["mid_price"] and first["mid_price"]
        else 0.0
    )

    # Payment methods aggregation: ONLY verified ASK-side (organic escrowed USDT supply)
    pm_stats: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"ask_ads": 0, "ask_usdt": 0.0, "ask_prices": []}
    )
    for r in p2p_rows:
        if r.get("is_promoted") or r["quote_side"] != "ASK":
            continue
        qty = r.get("tradable_quantity") or 0.0
        price = r.get("price")
        for m in r.get("payment_methods") or []:
            label = pretty_payment(m)
            st = pm_stats[label]
            st["ask_ads"] += 1
            st["ask_usdt"] += qty
            if price:
                st["ask_prices"].append(price)

    n_runs = len(timeseries)
    payment_methods = []
    for name, st in pm_stats.items():
        avg_ask_usdt = round(st["ask_usdt"] / n_runs, 1)
        payment_methods.append(
            {
                "name": name,
                "ask_ads": st["ask_ads"],
                "avg_ask_ads": round(st["ask_ads"] / n_runs, 1),
                "avg_ask_usdt": avg_ask_usdt,
                "avg_ask_price": round(mean(st["ask_prices"]), 2) if st["ask_prices"] else None,
            }
        )
    payment_methods.sort(key=lambda x: (-x["avg_ask_usdt"], -x["ask_ads"]))

    # Exchanges comparison
    ex_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in eq_rows:
        if r.get("is_valid_total_two_sided") and r.get("total_ask") and r.get("total_bid"):
            ex_groups[r["exchange"]].append(r)

    latest_run_id = runs_meta[-1][1]
    latest_eq_map = {r["exchange"]: r for r in eq_by_run.get(latest_run_id, [])}

    exchanges = []
    for ex_code, items in ex_groups.items():
        cur = latest_eq_map.get(ex_code) or items[-1]
        is_p2p = bool(cur.get("is_p2p_exchange"))
        avg_spread = round(
            mean(i["total_spread_pct"] for i in items if i["total_spread_pct"] is not None), 2
        )
        cur_ask = round(cur["total_ask"], 2) if cur.get("total_ask") else None
        cur_bid = round(cur["total_bid"], 2) if cur.get("total_bid") else None
        cur_spread = (
            round(cur["total_spread_pct"], 2)
            if cur.get("total_spread_pct") is not None
            else avg_spread
        )
        if cur_ask is None or cur_bid is None:
            continue
        exchanges.append(
            {
                "code": ex_code,
                "name": pretty_exchange(ex_code),
                "type": "P2P" if is_p2p else "Exchange",
                "total_ask": cur_ask,
                "total_bid": cur_bid,
                "spread_pct": cur_spread,
                "avg_spread_pct": avg_spread,
            }
        )
    exchanges.sort(key=lambda x: x["spread_pct"])

    # Latest orderbook snapshot
    latest_p2p_rows = sorted(
        p2p_by_run[latest_run_id],
        key=lambda r: (r["quote_side"], r["rank"]),
    )
    orderbook_snapshot = []
    for r in latest_p2p_rows:
        is_merchant = (r.get("advertiser_user_type") or "").lower() == "merchant"
        is_pro = bool(r.get("advertiser_pro_merchant"))
        tier = "Pro Merchant" if is_pro else ("Verificado" if is_merchant else "Estándar")
        orderbook_snapshot.append(
            {
                "side": r["quote_side"],
                "rank": r["rank"],
                "price": round(r["price"], 2),
                "qty_usdt": round(r["tradable_quantity"] or 0.0, 2),
                "liquidity_ars": round(r["liquidity_ars"] or 0.0, 0),
                "min_ars": round(r["min_single_trans_amount_ars"] or 0.0, 0),
                "max_ars": round(
                    r["dynamic_max_single_trans_amount_ars"]
                    or r["max_single_trans_amount_ars"]
                    or 0.0,
                    0,
                ),
                "is_promoted": bool(r.get("is_promoted")),
                "tier": tier,
                "orders_month": r.get("advertiser_month_orders") or 0,
                "finish_rate_pct": round((r.get("advertiser_month_finish_rate") or 0.0) * 100, 1),
                "payment_methods": [pretty_payment(m) for m in (r.get("payment_methods") or [])],
            }
        )

    first_art = runs_meta[0][0].astimezone(ART_TZ)
    last_art = runs_meta[-1][0].astimezone(ART_TZ)

    return {
        "meta": {
            "pair": "USDT / ARS",
            "updated_at_art": fmt_date_es(last_art, include_year=True),
            "window_label": f"{fmt_date_es(first_art)} — {last_art.strftime('%H:%M ART')}",
            "snapshots_count": n_runs,
            "venues_count": len(ex_groups),
        },
        "kpis": {
            "mid_price": latest["mid_price"],
            "best_ask": latest["best_ask"],
            "best_bid": latest["best_bid"],
            "mid_change_pct": mid_change_pct,
            "spread_pct": latest["spread_pct"],
            "spread_abs_ars": latest["spread_abs_ars"],
            "avg_spread_pct": round(mean(spreads), 3) if spreads else None,
            "min_spread_pct": round(min(spreads), 3) if spreads else None,
            "max_spread_pct": round(max(spreads), 3) if spreads else None,
            "ask_liq_usdt": latest["ask_liq_usdt"],
            "ask_liq_ars": latest["ask_liq_ars"],
            "avg_ask_liq_usdt": round(mean(ask_liqs), 1) if ask_liqs else None,
            "min_ask_liq_usdt": round(min(ask_liqs), 1) if ask_liqs else None,
            "max_ask_liq_usdt": round(max(ask_liqs), 1) if ask_liqs else None,
            "ask_ads_count": latest["ask_ads_count"],
            "spot_mid": latest["spot_mid"],
            "p2p_vs_spot_pct": latest["p2p_vs_spot_pct"],
            "p2p_vs_spot_ars": (
                round(latest["mid_price"] - latest["spot_mid"], 2)
                if latest["mid_price"] and latest["spot_mid"]
                else None
            ),
        },
        "timeseries": timeseries,
        "payment_methods": payment_methods[:10],
        "exchanges": exchanges,
        "orderbook": orderbook_snapshot,
    }


def main() -> None:
    WEB_DIR.mkdir(parents=True, exist_ok=True)
    payload = build_payload()

    json_path = WEB_DIR / "dashboard_data.json"
    js_path = WEB_DIR / "dashboard_data.js"

    encoded = json.dumps(payload, ensure_ascii=False, indent=2)
    json_path.write_text(encoded, encoding="utf-8")
    js_path.write_text(
        f"// Local file:// fallback generated by build_dashboard_data.py\nwindow.__DASHBOARD_DATA__ = {encoded};\n",
        encoding="utf-8",
    )

    print(f"Wrote {json_path} ({json_path.stat().st_size / 1024:.1f} KB)")
    print("KPIs:", json.dumps(payload["kpis"], ensure_ascii=False))


if __name__ == "__main__":
    main()
