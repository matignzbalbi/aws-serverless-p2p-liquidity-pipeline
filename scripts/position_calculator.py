"""Live positioning & spread calculator for Binance P2P filtered segments vs Binance Spot.

Queries Binance P2P with real competition filters (e.g. MercadoPagoNew + 30,000 ARS)
and live Binance Spot USDT/ARS reference quotes, optionally highlights a target advertiser
nickname and local watchlist entries, and computes exact P2P<->P2P and P2P<->Spot spreads
by target rank (#1, #2, #3, #5).

Examples:
    python scripts/position_calculator.py
    python scripts/position_calculator.py --pay-type MercadoPagoNew --amount 30000 --nick YourNickname
    python scripts/position_calculator.py --pay-type BancoBrubankNew --amount 50000 --my-bid 1742 --my-ask 1750
    python scripts/position_calculator.py --pay-type MercadoPagoNew --amount 30000 --maker-fee 0.20
"""

from __future__ import annotations

import argparse
import os
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from p2p_analytics.clients.binance_p2p import BinanceP2PClient  # noqa: E402
from p2p_analytics.clients.http import build_http_session  # noqa: E402
from p2p_analytics.transform.orderbook import transform_binance_orderbook  # noqa: E402

CRIPTOYA_BINANCE_URL = "https://criptoya.com/api/binance/USDT/ARS/500"
WATCHLIST_PATH = PROJECT_ROOT / "analytics" / "watchlist_bots.txt"


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Live Binance P2P filtered segment & positioning spread calculator vs Binance Spot."
    )
    parser.add_argument(
        "--pay-type",
        default="MercadoPagoNew",
        help="Binance payType identifier (e.g. MercadoPagoNew, BancoBrubankNew, LemonCash, BankArgentina, NaranjaX, or 'all'). Default: MercadoPagoNew",
    )
    parser.add_argument(
        "--amount",
        type=float,
        default=30000.0,
        help="Reference fiat amount in ARS (transAmount filter; 0 = no filter). Default: 30000",
    )
    parser.add_argument(
        "--publisher-type",
        default="all",
        help="Binance publisherType: 'all' (merchants + users) or 'merchant'. Default: all",
    )
    parser.add_argument(
        "--nick",
        default=os.getenv("P2P_NICKNAME", ""),
        help="Optional Binance P2P advertiser nickname to highlight (or set P2P_NICKNAME env var)",
    )
    parser.add_argument(
        "--pages",
        type=int,
        default=2,
        help="Pages of 20 ads to inspect per side (default: 2 = Top 40 filtered)",
    )
    parser.add_argument(
        "--maker-fee",
        type=float,
        default=0.20,
        help="Your Binance P2P maker fee in percent per side (default: 0.20)",
    )
    parser.add_argument("--my-bid", type=float, default=None, help="Optional simulated BID price (buying USDT on P2P)")
    parser.add_argument("--my-ask", type=float, default=None, help="Optional simulated ASK price (selling USDT on P2P)")
    parser.add_argument("--top", type=int, default=12, help="Rows to display per side (default: 12)")
    parser.add_argument(
        "--scan-methods",
        action="store_true",
        help="Scan all 10 major Argentine payment methods live at --amount and flag net-profitable ones",
    )
    parser.add_argument(
        "--radar",
        action="store_true",
        help="Auto-detect your active ads (--nick) and show your live rank, USDT ahead, and gap to #1/#2 across ALL your payment methods",
    )
    parser.add_argument(
        "--watch",
        type=int,
        default=0,
        help="Used with --radar: refresh automatically every N seconds (recommended: 180; minimum safe: 120s)",
    )
    parser.add_argument(
        "--ladder",
        action="store_true",
        help="Show the GLOBAL Binance P2P ladder (Top 20, no payType/amount filter), highlighting ranks #8-#15 and --nick",
    )
    parser.add_argument(
        "--side",
        choices=["both", "ask", "bid"],
        default="both",
        help="Side to display with --ladder: both, ask (selling USDT), or bid (buying USDT). Default: both",
    )
    return parser.parse_args()


def _load_bot_watchlist() -> set[str]:
    if not WATCHLIST_PATH.exists():
        return set()
    bots: set[str] = set()
    for line in WATCHLIST_PATH.read_text(encoding="utf-8").splitlines():
        cleaned = line.strip()
        if not cleaned or cleaned.startswith("#"):
            continue
        nick = cleaned.split("|", 1)[0].strip()
        if nick:
            bots.add(nick.lower())
    return bots


def _fetch_criptoya_binance(
    session: requests.Session,
) -> tuple[float | None, float | None, float | None, float | None]:
    """Fetch CriptoYa Binance Spot quote: returns (total_bid, total_ask, raw_bid, raw_ask)."""
    try:
        r = session.get(CRIPTOYA_BINANCE_URL, timeout=10)
        if r.status_code == 200:
            d = r.json()
            return (
                float(d["totalBid"]),
                float(d["totalAsk"]),
                float(d["bid"]),
                float(d["ask"]),
            )
    except Exception:
        pass
    return None, None, None, None


def _simulate_rank(organic_prices: list[float], my_price: float, side: str) -> int:
    if side == "ASK":
        better = sum(1 for p in organic_prices if p < my_price)
    else:
        better = sum(1 for p in organic_prices if p > my_price)
    return better + 1


def _print_book_side(
    label: str,
    rows: list[dict[str, Any]],
    *,
    my_nick_lower: str,
    bots_lower: set[str],
    top_n: int,
) -> None:
    print(f"\n  --- {label} (Top {min(top_n, len(rows))} de {len(rows)} filtrados) ---")
    print(f"  {'#':>2s} {'Precio':>9s} {'Tipo':<6s} {'Qty(USDT)':>10s} {'Rango (ARS)':>21s} {'Ord':>6s} {'Fin%':>6s} {'Anunciante':<20s} {'Tags'}")
    print("  " + "-" * 98)
    for r in rows[:top_n]:
        nick = r["advertiser_nickname"] or "-"
        nl = nick.lower()
        tags = []
        if r["is_promoted"]:
            tags.append("PROMO")
        if my_nick_lower and nl == my_nick_lower:
            tags.append("<<< TUYO")
        if nl in bots_lower:
            tags.append("BOT")
        utype = "MERCH" if r["advertiser_user_type"] == "merchant" else "USER"
        rng = f"{(r['min_single_trans_amount_ars'] or 0):>9,.0f}-{(r['dynamic_max_single_trans_amount_ars'] or 0):<10,.0f}"
        fin = f"{(r['advertiser_month_finish_rate'] or 0)*100:5.1f}%"
        print(
            f"  {r['rank']:>2d} {r['price']:>9.2f} {utype:<6s} {(r['tradable_quantity'] or 0):>10.2f} "
            f"{rng:>21s} {(r['advertiser_month_orders'] or 0):>6d} {fin:>6s} {nick[:20]:<20s} {' '.join(tags)}"
        )

    # Also print user's own ad if it appeared below top_n
    if my_nick_lower:
        own_below = [r for r in rows[top_n:] if (r["advertiser_nickname"] or "").lower() == my_nick_lower]
        for r in own_below:
            print(
                f"  >>> TU ANUNCIO EN #{r['rank']:02d}: precio={r['price']:.2f} | "
                f"qty={r['tradable_quantity']:.2f} USDT | rango={r['min_single_trans_amount_ars']:,.0f}-{r['dynamic_max_single_trans_amount_ars']:,.0f} ARS"
            )


def _is_paid_promoted(item: dict[str, Any], side: str, next_price: float | None = None) -> bool:
    """Distinguish true paid 'Promoted Ad' banners from organic #1 ads tagged with privilegeType=1."""
    priv = item.get("privilegeType")
    if priv is None:
        return False
    if item.get("privilegeDesc") or priv == 8:
        return True
    # If Binance tags organic #1 with privilegeType=1, only treat it as promoted if its price
    # is out-of-order (worse than #2, like the yellow Promoted Ad banner).
    if next_price is not None:
        try:
            p = float(item["adv"]["price"])
            if side == "ASK" and p > next_price:
                return True
            if side == "BID" and p < next_price:
                return True
        except (KeyError, TypeError, ValueError):
            pass
    return False


def _filter_organic_items(items: list[dict[str, Any]], side: str) -> list[dict[str, Any]]:
    """Keep all real organic orderbook rows while excluding out-of-order paid Promoted Ads."""
    out: list[dict[str, Any]] = []
    for idx, item in enumerate(items):
        next_price = None
        if idx + 1 < len(items):
            try:
                next_price = float(items[idx + 1]["adv"]["price"])
            except (KeyError, TypeError, ValueError):
                next_price = None
        if _is_paid_promoted(item, side, next_price):
            continue
        out.append(item)
    return out


def _scan_all_methods(
    client: BinanceP2PClient,
    *,
    amount: float,
    publisher_type: str | None,
    maker_fee: float,
    spot_total_bid: float | None,
    spot_total_ask: float | None,
) -> None:
    methods = [
        ("MercadoPagoNew", "Mercadopago"),
        ("BankArgentina", "Bank Transfer"),
        ("BancoBrubankNew", "Brubank"),
        ("NaranjaX", "Naranja X"),
        ("LemonCash", "Lemon Cash"),
        ("UalaNew", "Uala (UalaNew)"),
        ("Prex", "Prex"),
        ("personalpay", "Personal Pay"),
        ("Beloapp", "Belo app"),
        ("Fiwind", "Fiwind"),
    ]
    trans_amount = amount if amount > 0 else None
    print("=" * 116)
    if spot_total_bid and spot_total_ask:
        print(
            f"ESCANEO EN VIVO (monto={amount:,.0f} ARS | fees P2P={2*maker_fee:.2f}% | "
            f"CriptoYa Binance: totalBid={spot_total_bid:.2f} / totalAsk={spot_total_ask:.2f})"
        )
    else:
        print(f"ESCANEO EN VIVO (monto={amount:,.0f} ARS | fees P2P={2*maker_fee:.2f}%)")
    print("=" * 116)
    print(
        f"  {'Metodo':<16s} {'Avisos':>8s} {'#1 BID':>8s} {'#1 ASK':>8s} {'#1 P2P Nt':>10s} "
        f"{'#3 BID':>8s} {'#3 ASK':>8s} {'#3 P2P Nt':>10s} {'CY Spot Nt':>11s} {'Veredicto'}"
    )
    print("  " + "-" * 112)

    for mid, label in methods:
        snap = client.fetch_orderbook(
            asset="USDT",
            fiat="ARS",
            rows=10,
            pages=1,
            pay_types=(mid,),
            publisher_type=publisher_type,
            trans_amount=trans_amount,
            inter_side_delay_seconds=0.15,
        )
        asks = [float(x["adv"]["price"]) for x in _filter_organic_items(snap.buy_raw.get("data") or [], "ASK")]
        bids = [float(x["adv"]["price"]) for x in _filter_organic_items(snap.sell_raw.get("data") or [], "BID")]
        ta, tb = snap.buy_raw.get("total", 0), snap.sell_raw.get("total", 0)
        if asks and bids:
            a1, b1 = asks[0], bids[0]
            a3 = asks[min(2, len(asks) - 1)]
            b3 = bids[min(2, len(bids) - 1)]
            net1 = ((a1 - b1) / b1 * 100.0) - (2.0 * maker_fee)
            net3 = ((a3 - b3) / b3 * 100.0) - (2.0 * maker_fee)
            # CriptoYa totalBid already includes Binance Spot trade + ARS fiat withdrawal fees;
            # only subtract our P2P maker fee on the BID side.
            b1_spot = (((spot_total_bid - b1) / b1 * 100.0) - maker_fee) if spot_total_bid else None
            spot_s = f"{b1_spot:+10.3f}%" if b1_spot is not None else "        N/A"
            if net1 > 0.05:
                verdict = "OK #1 P2P"
            elif net3 > 0.05:
                verdict = "SOLO #2-#3"
            elif b1_spot is not None and b1_spot > 0.15:
                verdict = "OK BID->SPOT"
            else:
                verdict = "EVITAR"
            print(
                f"  {label:<16s} {ta:3d}/{tb:<4d} {b1:8.2f} {a1:8.2f} {net1:+9.3f}% "
                f"{b3:8.2f} {a3:8.2f} {net3:+9.3f}% {spot_s} {verdict}"
            )
        time.sleep(0.15)
    print("=" * 116)


def _find_user_active_ads(
    client: BinanceP2PClient,
    *,
    nick_lower: str,
    amount: float,
    publisher_type: str | None,
) -> list[dict[str, Any]]:
    """Locate user's active ASK/BID ads to auto-discover their price, qty, and payment methods."""
    trans_amount = amount if amount > 0 else None
    found: dict[tuple[str, str], dict[str, Any]] = {}

    # 1) Search general book (first 5 pages = Top 100)
    snap = client.fetch_orderbook(
        asset="USDT",
        fiat="ARS",
        rows=20,
        pages=5,
        pay_types=(),
        publisher_type=publisher_type,
        trans_amount=trans_amount,
        inter_side_delay_seconds=0.15,
    )
    for side_label, raw_side in (("ASK", snap.buy_raw), ("BID", snap.sell_raw)):
        for item in raw_side.get("data") or []:
            nick = ((item.get("advertiser") or {}).get("nickName") or "").lower()
            if nick == nick_lower:
                adv = item["adv"]
                methods = [
                    (m.get("identifier") or m.get("payType") or "").strip()
                    for m in (adv.get("tradeMethods") or [])
                    if (m.get("identifier") or m.get("payType"))
                ]
                found[(side_label, str(adv["advNo"]))] = {
                    "side": side_label,
                    "adv_no": str(adv["advNo"]),
                    "price": float(adv["price"]),
                    "qty": float(adv.get("tradableQuantity") or 0),
                    "min_ars": float(adv.get("minSingleTransAmount") or 0),
                    "max_ars": float(adv.get("dynamicMaxSingleTransAmount") or 0),
                    "methods": methods,
                    "orders": (item.get("advertiser") or {}).get("monthOrderCount"),
                }

    # 2) If not found in general book (e.g., niche-only ad), probe common Argentine methods
    if not found:
        for probe_method in ("BankArgentina", "personalpay", "Prex", "Beloapp", "Fiwind", "MercadoPagoNew"):
            snap_m = client.fetch_orderbook(
                asset="USDT",
                fiat="ARS",
                rows=20,
                pages=2,
                pay_types=(probe_method,),
                publisher_type=publisher_type,
                trans_amount=trans_amount,
                inter_side_delay_seconds=0.15,
            )
            for side_label, raw_side in (("ASK", snap_m.buy_raw), ("BID", snap_m.sell_raw)):
                for item in raw_side.get("data") or []:
                    nick = ((item.get("advertiser") or {}).get("nickName") or "").lower()
                    if nick == nick_lower:
                        adv = item["adv"]
                        methods = [
                            (m.get("identifier") or m.get("payType") or "").strip()
                            for m in (adv.get("tradeMethods") or [])
                            if (m.get("identifier") or m.get("payType"))
                        ]
                        found[(side_label, str(adv["advNo"]))] = {
                            "side": side_label,
                            "adv_no": str(adv["advNo"]),
                            "price": float(adv["price"]),
                            "qty": float(adv.get("tradableQuantity") or 0),
                            "min_ars": float(adv.get("minSingleTransAmount") or 0),
                            "max_ars": float(adv.get("dynamicMaxSingleTransAmount") or 0),
                            "methods": methods,
                            "orders": (item.get("advertiser") or {}).get("monthOrderCount"),
                        }
            if found:
                break

    return list(found.values())


def _run_radar_once(
    client: BinanceP2PClient,
    *,
    nick: str,
    amount: float,
    publisher_type: str | None,
    cached_targets: list[tuple[str, list[str]]] | None = None,
) -> list[tuple[str, list[str]]]:
    """Run one lightweight radar pass.

    When `cached_targets` is provided (subsequent --watch ticks), skips the global
    10-request scan and queries only 1 page (rows=20) per active payment method
    (~5 POSTs total per refresh instead of ~20).
    """
    nick_lower = nick.strip().lower()
    now_str = datetime.now().strftime("%H:%M:%S")
    trans_amount = amount if amount > 0 else None

    print("=" * 112)
    print(f"RADAR PERSONAL EN VIVO — {nick} | Hora: {now_str} | Filtro monto: {amount:,.0f} ARS")
    print("=" * 112)

    targets: list[dict[str, Any]] = []
    if cached_targets:
        for side, methods in cached_targets:
            targets.append({"side": side, "methods": methods, "price": None, "qty": None, "min_ars": None, "max_ars": None, "orders": None})
    else:
        targets = _find_user_active_ads(
            client,
            nick_lower=nick_lower,
            amount=amount,
            publisher_type=publisher_type,
        )

    if not targets:
        print(f"  No se encontraron anuncios activos de '{nick}' en el Top 100 ni en los metodos principales.")
        print("  (Verifica que el anuncio este Online y cubra el monto --amount.)")
        print("=" * 112)
        return []

    discovered_cache: list[tuple[str, list[str]]] = []

    for ad in targets:
        side = ad["side"]
        trade_type = "BUY" if side == "ASK" else "SELL"
        methods = ad["methods"]
        discovered_cache.append((side, methods))

        method_results: list[dict[str, Any]] = []
        my_price = ad["price"]
        my_qty = ad["qty"]
        my_min = ad["min_ars"]
        my_max = ad["max_ars"]
        my_orders = ad["orders"]

        for mid in methods:
            # 1 page of 20 ads = only 1 POST per payment method (5 POSTs total for 5 methods)
            raw_side, _ = client.fetch_side(
                asset="USDT",
                fiat="ARS",
                trade_type=trade_type,
                rows=20,
                page=1,
                pay_types=(mid,),
                publisher_type=publisher_type,
                trans_amount=trans_amount,
            )
            org_items = _filter_organic_items(raw_side.get("data") or [], side)
            p1 = float(org_items[0]["adv"]["price"]) if len(org_items) >= 1 else None
            p2 = float(org_items[1]["adv"]["price"]) if len(org_items) >= 2 else None

            my_rank = None
            usdt_ahead = 0.0
            for idx, item in enumerate(org_items, start=1):
                item_nick = ((item.get("advertiser") or {}).get("nickName") or "").lower()
                if item_nick == nick_lower:
                    my_rank = idx
                    adv_live = item["adv"]
                    my_price = float(adv_live["price"])
                    my_qty = float(adv_live.get("tradableQuantity") or 0)
                    my_min = float(adv_live.get("minSingleTransAmount") or 0)
                    my_max = float(adv_live.get("dynamicMaxSingleTransAmount") or 0)
                    my_orders = (item.get("advertiser") or {}).get("monthOrderCount")
                    break
                usdt_ahead += float((item.get("adv") or {}).get("tradableQuantity") or 0)

            method_results.append(
                {"mid": mid, "my_rank": my_rank, "usdt_ahead": usdt_ahead, "p1": p1, "p2": p2}
            )
            time.sleep(0.25)

        if my_price is not None:
            print(
                f"\n  ANUNCIO ACTIVO [{side}] | Precio: ${my_price:,.2f} | Stock: {my_qty or 0:.2f} USDT | "
                f"Rango: {my_min or 0:,.0f}-{my_max or 0:,.0f} ARS | Ordenes mes: {my_orders}"
            )
        else:
            print(f"\n  ANUNCIO [{side}] | (No visto en el Top 20 de tus metodos — puede estar pausado o >#20)")

        print(
            f"  {'Metodo':<18s} {'Puesto':>7s} {'USDT Adelante':>14s} {'Precio #1':>10s} {'Precio #2':>10s} "
            f"{'Delta a #1':>11s} {'Delta a #2':>11s} {'Estado'}"
        )
        print("  " + "-" * 106)

        ranks_found: list[int] = []
        for mr in method_results:
            mid, my_rank, usdt_ahead, p1, p2 = mr["mid"], mr["my_rank"], mr["usdt_ahead"], mr["p1"], mr["p2"]
            if my_rank is not None:
                ranks_found.append(my_rank)
                rank_s = f"#{my_rank}"
                ahead_s = f"{usdt_ahead:>10,.0f} USDT"
                if my_rank == 1:
                    status = "LIDER #1"
                elif my_rank == 2:
                    status = "TOP 2"
                elif my_rank <= 3:
                    status = "TOP 3"
                else:
                    status = f"TAPADO (#{my_rank})"
            else:
                rank_s = ">#20"
                ahead_s = "     >Top20"
                status = "FUERA TOP 20"

            if p1 is not None and my_price is not None:
                d1 = (p1 - 0.01 - my_price) if side == "ASK" else (p1 + 0.01 - my_price)
                d1_s = "YA SOS #1" if my_rank == 1 else f"{d1:+10.2f}"
            else:
                d1_s = "       N/A"
            if p2 is not None and my_price is not None:
                d2 = (p2 - 0.01 - my_price) if side == "ASK" else (p2 + 0.01 - my_price)
                d2_s = "YA TOP 2" if (my_rank is not None and my_rank <= 2) else f"{d2:+10.2f}"
            else:
                d2_s = "       N/A"

            p1_s = f"{p1:10.2f}" if p1 is not None else "       N/A"
            p2_s = f"{p2:10.2f}" if p2 is not None else "       N/A"
            print(
                f"  {mid:<18s} {rank_s:>7s} {ahead_s:>14s} {p1_s} {p2_s} {d1_s:>11s} {d2_s:>11s} {status}"
            )

        if ranks_found:
            top2_count = sum(1 for r in ranks_found if r <= 2)
            top3_count = sum(1 for r in ranks_found if r <= 3)
            print(
                f"\n  RESUMEN: Estas en Top 2 en {top2_count}/{len(methods)} metodos | "
                f"Top 3 en {top3_count}/{len(methods)} metodos."
            )
    print("=" * 112)
    return discovered_cache


def _run_global_ladder(
    client: BinanceP2PClient,
    *,
    nick: str,
    side_mode: str,
    publisher_type: str | None,
    bots_lower: set[str],
) -> None:
    """Display the GLOBAL Top 20 orderbook ladder (no payType/amount filter) with target zone #8-#15."""
    nick_lower = nick.strip().lower()
    now_str = datetime.now().strftime("%H:%M:%S")
    sides_to_fetch: list[tuple[str, str, str]] = []
    if side_mode in ("both", "ask"):
        sides_to_fetch.append(("ASK", "BUY", "ESCALERA GLOBAL ASK (VENTA DE USDT)"))
    if side_mode in ("both", "bid"):
        sides_to_fetch.append(("BID", "SELL", "ESCALERA GLOBAL BID (COMPRA DE USDT)"))

    print("=" * 112)
    nick_tag = f" — {nick}" if nick.strip() else ""
    print(f"ESCALERA GLOBAL BINANCE P2P (SIN FILTROS){nick_tag} | Hora: {now_str}")
    print("=" * 112)

    for side, trade_type, title in sides_to_fetch:
        # 2 pages x 20 rows = Top 40 global (only 2 POSTs per side!)
        raw_side, _ = client._fetch_side_pages(
            asset="USDT",
            fiat="ARS",
            trade_type=trade_type,  # type: ignore[arg-type]
            rows=20,
            start_page=1,
            pages=2,
            pay_types=(),
            publisher_type=publisher_type,
            inter_request_delay_seconds=0.2,
            trans_amount=None,
        )
        org = _filter_organic_items(raw_side.get("data") or [], side)
        print(f"\n  --- {title} (Top 20 organicos de {raw_side.get('total', '?')} activos) ---")
        print(
            f"  {'#':>2s} {'Zona':<5s} {'Precio':>9s} {'Tipo':<5s} {'Qty(USDT)':>10s} {'Rango (ARS)':>21s} "
            f"{'Ord':>6s} {'MP':<2s} {'Anunciante':<20s} {'Tags'}"
        )
        print("  " + "-" * 106)

        my_rank: int | None = None
        my_price: float | None = None
        my_qty: float | None = None
        usdt_ahead = 0.0
        my_ahead = 0.0

        for rank, item in enumerate(org, start=1):
            adv = item["adv"]
            adver = item.get("advertiser") or {}
            anick = adver.get("nickName") or "-"
            price = float(adv["price"])
            qty = float(adv.get("tradableQuantity") or 0)
            mn = float(adv.get("minSingleTransAmount") or 0)
            mx = float(adv.get("dynamicMaxSingleTransAmount") or 0)
            ords = int(adver.get("monthOrderCount") or 0)
            utype = "MERCH" if adver.get("userType") == "merchant" else "USER"
            mids = {(m.get("identifier") or m.get("payType") or "") for m in (adv.get("tradeMethods") or [])}
            has_mp = "SI" if "MercadoPagoNew" in mids else "NO"

            is_me = bool(nick_lower and anick.lower() == nick_lower)
            if is_me and my_rank is None:
                my_rank = rank
                my_price = price
                my_qty = qty
                my_ahead = usdt_ahead

            if rank <= 20:
                zone = "OBJ" if 8 <= rank <= 15 else ("TOP" if rank < 8 else "   ")
                tags = []
                if is_me:
                    tags.append("<<< TUYO")
                if anick.lower() in bots_lower:
                    tags.append("BOT")
                rng = f"{mn:>9,.0f}-{mx:<10,.0f}"
                print(
                    f"  {rank:>2d} {zone:<5s} {price:>9.2f} {utype:<5s} {qty:>10.2f} {rng:>21s} "
                    f"{ords:>6d} {has_mp:<2s} {anick[:20]:<20s} {' '.join(tags)}"
                )

            usdt_ahead += qty

        p8 = float(org[7]["adv"]["price"]) if len(org) >= 8 else None
        p15 = float(org[14]["adv"]["price"]) if len(org) >= 15 else None
        if my_rank is not None and my_price is not None:
            in_zone = "DENTRO DE ZONA #8-#15" if 8 <= my_rank <= 15 else (
                "MAS ARRIBA DEL #8" if my_rank < 8 else "DEBAJO DEL #15"
            )
            print(
                f"\n  >>> TU POSICION [{side}]: Global #{my_rank} ({in_zone}) | "
                f"Precio=${my_price:.2f} | Stock={my_qty:.2f} USDT | Adelante={my_ahead:,.0f} USDT"
            )
        else:
            print(f"\n  >>> TU POSICION [{side}]: No apareces en el Top 40 global (estas >#40 o sin anuncio en {side}).")

        if p8 is not None and p15 is not None:
            lo, hi = min(p8, p15), max(p8, p15)
            print(f"  >>> RANGO DE PRECIO PARA CAER EN ZONA #8-#15 [{side}]: ${lo:.2f} a ${hi:.2f} ARS")
        time.sleep(0.2)
    print("=" * 112)


def main() -> None:
    args = _parse_args()
    session = build_http_session()
    client = BinanceP2PClient(session=session)
    bots_lower = _load_bot_watchlist()
    my_nick_lower = args.nick.strip().lower()

    pay_types = () if args.pay_type.strip().lower() in {"", "all", "none"} else tuple(
        p.strip() for p in args.pay_type.split(",") if p.strip()
    )
    pub = None if args.publisher_type.strip().lower() in {"", "all", "none"} else args.publisher_type.strip()
    trans_amount = args.amount if args.amount > 0 else None

    if args.ladder:
        _run_global_ladder(
            client,
            nick=args.nick,
            side_mode=args.side,
            publisher_type=pub,
            bots_lower=bots_lower,
        )
        return

    if args.radar:
        if not my_nick_lower:
            print("Error: --radar requiere indicar --nick <nickname> o configurar P2P_NICKNAME en el entorno.")
            sys.exit(2)
        if args.watch > 0:
            interval = max(120, args.watch)
            if args.watch < 120:
                print(
                    f"  [SEGURIDAD] Intervalo ajustado automaticamente de {args.watch}s a {interval}s "
                    "(minimo seguro para evitar rate limits en tu IP residencial).\n"
                )
            cached: list[tuple[str, list[str]]] | None = None
            try:
                while True:
                    try:
                        cached = _run_radar_once(
                            client,
                            nick=args.nick,
                            amount=args.amount,
                            publisher_type=pub,
                            cached_targets=cached,
                        )
                    except Exception as exc:
                        msg = str(exc)
                        if "429" in msg or "451" in msg or "RateLimit" in type(exc).__name__:
                            print(f"\n  [CIRCUIT BREAKER] {type(exc).__name__}: {msg}. Deteniendo radar por seguridad.")
                            break
                        print(f"\n  [AVISO] Error transitorio ({type(exc).__name__}): {msg}")
                    wait_sec = max(60.0, interval + random.uniform(-12.0, 12.0))
                    print(f"  Proximo refresco ligero (solo 5 POSTs) en {int(round(wait_sec))}s... (Ctrl+C para salir)\n")
                    deadline = time.monotonic() + wait_sec
                    while time.monotonic() < deadline:
                        time.sleep(min(1.0, deadline - time.monotonic()))
            except KeyboardInterrupt:
                print("\nRadar detenido.")
        else:
            _run_radar_once(
                client,
                nick=args.nick,
                amount=args.amount,
                publisher_type=pub,
            )
        return

    spot_total_bid, spot_total_ask, spot_raw_bid, spot_raw_ask = _fetch_criptoya_binance(session)
    if args.scan_methods:
        _scan_all_methods(
            client,
            amount=args.amount,
            publisher_type=pub,
            maker_fee=args.maker_fee,
            spot_total_bid=spot_total_bid,
            spot_total_ask=spot_total_ask,
        )
        return
    snap = client.fetch_orderbook(
        asset="USDT",
        fiat="ARS",
        rows=20,
        pages=args.pages,
        pay_types=pay_types,
        publisher_type=pub,
        inter_side_delay_seconds=0.25,
        trans_amount=trans_amount,
    )
    table, _ = transform_binance_orderbook(
        snap, run_id="poscalc", ingestion_ts_utc=datetime.now(timezone.utc)
    )
    rows = table.to_pylist()
    ask_rows = [r for r in rows if r["quote_side"] == "ASK"]
    bid_rows = [r for r in rows if r["quote_side"] == "BID"]

    org_asks = [r["price"] for r in ask_rows if not r["is_promoted"]]
    org_bids = [r["price"] for r in bid_rows if not r["is_promoted"]]

    print("=" * 102)
    print("CALCULADORA DE POSICIONAMIENTO Y SPREAD EN VIVO — BINANCE P2P vs BINANCE SPOT")
    print("=" * 102)
    print(
        f"  Filtro     : payTypes={list(pay_types) or ['TODOS']} | monto={f'{args.amount:,.0f} ARS' if trans_amount else 'SIN FILTRO'} | "
        f"publisher={pub or 'TODOS (Merchants + Users)'}"
    )
    print(
        f"  Fees       : P2P Maker={args.maker_fee:.2f}% / lado | "
        f"CriptoYa Binance -> totalBid: {spot_total_bid:.2f} / totalAsk: {spot_total_ask:.2f} "
        f"(sin comisiones: {spot_raw_bid:.2f}/{spot_raw_ask:.2f})"
        if (spot_total_bid and spot_total_ask)
        else f"  Fees       : P2P Maker={args.maker_fee:.2f}% / lado | CriptoYa Binance: N/A"
    )

    _print_book_side("ASK (Si publicas VENTA de USDT / competis con vendedores)", ask_rows, my_nick_lower=my_nick_lower, bots_lower=bots_lower, top_n=args.top)
    _print_book_side("BID (Si publicas COMPRA de USDT / competis con compradores)", bid_rows, my_nick_lower=my_nick_lower, bots_lower=bots_lower, top_n=args.top)

    # Positioning matrix for organic ranks #1, #2, #3, #5
    print("\n" + "=" * 102)
    print("MATRIZ DE POSICIONAMIENTO ORGANICO (SIN PROMOS) — SPREAD BRUTO vs NETO")
    print("=" * 102)
    print(
        f"  {'Objetivo':<12s} {'Tu BID':>9s} {'Tu ASK':>9s} {'P2P Bruto':>10s} {'P2P Neto':>10s} "
        f"{'BID->Spot Br':>13s} {'BID->Spot Nt':>13s} {'Spot->ASK Nt':>13s}"
    )
    print("  " + "-" * 96)

    for target_rank in (1, 2, 3, 5):
        if len(org_asks) < target_rank or len(org_bids) < target_rank:
            continue
        # To beat target_rank by 0.01 ARS (or match it)
        ask_p = org_asks[target_rank - 1]
        bid_p = org_bids[target_rank - 1]
        p2p_gross = (ask_p - bid_p) / bid_p * 100.0
        p2p_net = p2p_gross - (2.0 * args.maker_fee)

        if spot_total_bid and spot_total_ask:
            b2s_gross = (spot_total_bid - bid_p) / bid_p * 100.0
            b2s_net = b2s_gross - args.maker_fee
            s2a_net = ((ask_p - spot_total_ask) / spot_total_ask * 100.0) - args.maker_fee
            b2s_g_s, b2s_n_s, s2a_n_s = f"{b2s_gross:+12.3f}%", f"{b2s_net:+12.3f}%", f"{s2a_net:+12.3f}%"
        else:
            b2s_g_s = b2s_n_s = s2a_n_s = "          N/A"

        print(
            f"  Puesto #{target_rank:<4d} {bid_p:>9.2f} {ask_p:>9.2f} {p2p_gross:+9.3f}% {p2p_net:+9.3f}% "
            f"{b2s_g_s} {b2s_n_s} {s2a_n_s}"
        )

    # Optional custom price simulation
    if args.my_bid is not None or args.my_ask is not None:
        print("\n" + "=" * 102)
        print("SIMULACION CON TUS PRECIOS OBJETIVO")
        print("=" * 102)
        if args.my_bid is not None:
            r_bid = _simulate_rank(org_bids, args.my_bid, "BID")
            extra = ""
            if spot_total_bid:
                net_s = ((spot_total_bid - args.my_bid) / args.my_bid * 100.0) - args.maker_fee
                gan_100k = 100000.0 * (net_s / 100.0)
                extra = f" | BID->CY Spot neto: {net_s:+.3f}% ({gan_100k:+,.0f} ARS c/100k)"
            print(f"  Tu BID = {args.my_bid:.2f} ARS -> quedas en puesto organico #{r_bid}{extra}")
        if args.my_ask is not None:
            r_ask = _simulate_rank(org_asks, args.my_ask, "ASK")
            extra = ""
            if spot_total_ask:
                net_s = ((args.my_ask - spot_total_ask) / spot_total_ask * 100.0) - args.maker_fee
                gan_100k = 100000.0 * (net_s / 100.0)
                extra = f" | CY Spot->ASK neto: {net_s:+.3f}% ({gan_100k:+,.0f} ARS c/100k)"
            print(f"  Tu ASK = {args.my_ask:.2f} ARS -> quedas en puesto organico #{r_ask}{extra}")
        if args.my_bid is not None and args.my_ask is not None:
            p2p_net = ((args.my_ask - args.my_bid) / args.my_bid * 100.0) - (2.0 * args.maker_fee)
            gan_100k = 100000.0 * (p2p_net / 100.0)
            print(f"  Vuelta completa P2P->P2P neta: {p2p_net:+.3f}% ({gan_100k:+,.0f} ARS c/100k rotados)")
    print("=" * 102)


if __name__ == "__main__":
    main()
