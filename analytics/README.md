# Analytics & Visualization Layer (Fase 3)

Este directorio contendrá:
- Consultas SQL y vistas de **Amazon Athena** sobre las tablas `p2p_orderbook` y `exchange_quotes`:
  - Spread promedio y máximo por franja horaria y día de la semana.
  - Liquidez disponible (USDT / ARS) y mejores márgenes por método de pago (`UNNEST(payment_methods)`).
  - Ventanas de arbitraje entre Binance P2P y exchanges locales (Lemon, Fiwind, Belo, Ripio, etc.).
- Notebooks exploratorios o dashboard en **Power BI / Streamlit / Matplotlib**.
