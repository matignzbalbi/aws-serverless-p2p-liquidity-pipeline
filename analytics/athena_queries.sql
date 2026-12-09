-- =============================================================================
-- Amazon Athena Starter Queries (Región: sa-east-1)
-- Workgroup: p2p-liquidity-analytics-dev
-- Database : p2p_liquidity_analytics_dev
-- IMPORTANTE: Siempre filtrar por particiones (year, month, day) para minimizar
--             datos escaneados y mantener el costo prácticamente en $0.
-- =============================================================================

-- 1) Verificación rápida: últimos anuncios cargados en Binance P2P
SELECT
    ingestion_ts_utc,
    quote_side,
    rank,
    price,
    is_promoted,
    tradable_quantity,
    liquidity_ars,
    snapshot_spread_pct,
    advertiser_nickname,
    payment_methods_csv
FROM p2p_orderbook
WHERE year = '2026'
  AND month = '12'
ORDER BY ingestion_ts_utc DESC, quote_side, rank
LIMIT 20;

-- 2) Evolución del spread orgánico y liquidez Top-10 por corrida (en hora Argentina UTC-3)
SELECT
    date_add('hour', -3, ingestion_ts_utc) AS ts_argentina,
    run_id,
    MAX(snapshot_best_ask) AS best_ask_ars,
    MAX(snapshot_best_bid) AS best_bid_ars,
    MAX(snapshot_spread_abs_ars) AS spread_ars,
    ROUND(MAX(snapshot_spread_pct), 3) AS spread_pct,
    ROUND(SUM(CASE WHEN quote_side = 'ASK' THEN tradable_quantity ELSE 0 END), 2) AS ask_liq_usdt,
    ROUND(SUM(CASE WHEN quote_side = 'BID' THEN tradable_quantity ELSE 0 END), 2) AS bid_liq_usdt
FROM p2p_orderbook
WHERE year = '2026'
  AND month = '12'
GROUP BY ingestion_ts_utc, run_id
ORDER BY ts_argentina DESC;

-- 3) Liquidez y precio promedio por método de pago (usando UNNEST sobre array<string>)
SELECT
    payment_method,
    COUNT(*) FILTER (WHERE quote_side = 'ASK') AS ask_ads,
    COUNT(*) FILTER (WHERE quote_side = 'BID') AS bid_ads,
    ROUND(AVG(price) FILTER (WHERE quote_side = 'ASK'), 2) AS avg_ask_ars,
    ROUND(AVG(price) FILTER (WHERE quote_side = 'BID'), 2) AS avg_bid_ars,
    ROUND(SUM(tradable_quantity) FILTER (WHERE quote_side = 'ASK'), 2) AS total_ask_usdt,
    ROUND(SUM(tradable_quantity) FILTER (WHERE quote_side = 'BID'), 2) AS total_bid_usdt
FROM p2p_orderbook
CROSS JOIN UNNEST(payment_methods) AS t(payment_method)
WHERE year = '2026'
  AND month = '12'
  AND NOT is_promoted
GROUP BY payment_method
ORDER BY (ask_ads + bid_ads) DESC
LIMIT 15;

-- 4) Comparativa Binance P2P vs Binance Spot y exchanges locales (CriptoYa)
SELECT
    exchange,
    is_p2p_exchange,
    COUNT(*) AS valid_quotes,
    ROUND(AVG(total_ask), 2) AS avg_total_ask,
    ROUND(AVG(total_bid), 2) AS avg_total_bid,
    ROUND(AVG(total_spread_pct), 2) AS avg_net_spread_pct,
    ROUND(MAX(arb_buy_p2p_sell_exchange_pct), 3) AS max_arb_p2p_to_ex_pct,
    ROUND(MAX(arb_buy_exchange_sell_p2p_pct), 3) AS max_arb_ex_to_p2p_pct
FROM exchange_quotes
WHERE year = '2026'
  AND month = '12'
  AND is_valid_total_two_sided = TRUE
GROUP BY exchange, is_p2p_exchange
ORDER BY avg_net_spread_pct ASC;

-- 5) Market-maker / high-frequency advertiser tracking (example template):
--    Compares position (rank), price, liquidity, and distance vs. P2P mid & Binance Spot
--    Replace MARKET_MAKER_A / MARKET_MAKER_B with target advertiser nicknames.
SELECT
    date_add('hour', -3, p.ingestion_ts_utc) AS ts_argentina,
    p.advertiser_nickname,
    p.quote_side,
    p.rank,
    p.price AS advertiser_price_ars,
    p.snapshot_best_ask,
    p.snapshot_best_bid,
    ROUND(p.price_vs_mid_pct, 3) AS dist_vs_p2p_mid_pct,
    p.tradable_quantity AS qty_usdt,
    p.min_single_trans_amount_ars,
    p.dynamic_max_single_trans_amount_ars,
    s.ask AS binance_spot_ask,
    s.bid AS binance_spot_bid,
    ROUND(((p.price - s.ask) / NULLIF(s.ask, 0)) * 100, 3) AS diff_vs_spot_ask_pct
FROM p2p_orderbook p
LEFT JOIN exchange_quotes s
    ON p.run_id = s.run_id
   AND s.exchange = 'binance'
   AND s.year = p.year
   AND s.month = p.month
   AND s.day = p.day
WHERE p.year = '2026'
  AND p.month = '12'
  AND p.advertiser_nickname IN ('MARKET_MAKER_A', 'MARKET_MAKER_B')
ORDER BY ts_argentina DESC, p.quote_side, p.advertiser_nickname
LIMIT 100;
