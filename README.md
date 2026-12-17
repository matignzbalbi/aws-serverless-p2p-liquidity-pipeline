# Serverless P2P Liquidity & Spread Analytics Pipeline (AWS + Terraform)

A **100% serverless AWS Data Lake & Analytics pipeline** engineered with **Terraform** to ingest, validate, store, and analyze real-world **USDT/ARS** orderbook depth, payment-method liquidity, and multi-exchange spreads (Binance P2P + CriptoYa) for **under USD 0.20/month**.

Designed end-to-end following **AWS Certified Data Engineer – Associate (`DEA-C01`)** and **AWS Well-Architected FinOps & Security** best practices.

![AWS Serverless Data Lake Architecture](docs/diagrams/architecture_en.png)

---

## Why This Project Exists

Instead of building a notebook around a static Kaggle CSV, this pipeline targets **live, messy financial market APIs** that introduce real production data-engineering challenges:
- Unofficial frontend JSON endpoints prone to **schema drift**
- Regional IP geo-blocking (`HTTP 451`) in US AWS regions
- Promoted/sponsored listings that distort or invert spreads
- One-sided or malformed exchange quotes (`ask=0` / `bid=0`)
- Strict **FinOps guardrails** to operate 24/7 near `$0` without paid Glue Crawlers or idle compute

---

## Key Architectural & Engineering Decisions

| Domain | Decision Implemented | Engineering Rationale |
| :--- | :--- | :--- |
| **Infrastructure as Code** | 100% **Terraform** ([infra/terraform/](infra/terraform/)) | Reproducible, reviewable deployments (`terraform plan/apply`), zero ClickOps, and built-in region guardrails. |
| **Region Guardrail (`sa-east-1`)** | Explicit `validation` block in [variables.tf](infra/terraform/variables.tf) blocking `us-*` + `GeoBlockedError` in Python | Binance P2P blocks US datacenter IPs (`HTTP 451`). Enforcing `sa-east-1` (São Paulo) at IaC plan time prevents accidental broken deploys and lowers latency to South America. |
| **2-Layer Immutable Data Lake** | `raw/` (gzip-compressed `.json.gz`, 30d TTL) + `processed/` (Snappy **Apache Parquet**, Hive-partitioned `year/month/day`) | Keeps raw evidence immutable (~24x smaller via Gzip) so schema-drift bugs can be fixed and historically reprocessed (`scripts/reprocess_raw_local.py`) without re-querying APIs. |
| **Zero-Cost Partitioning** | **AWS Glue Data Catalog** with **Partition Projection** ([glue_athena.tf](infra/terraform/glue_athena.tf)) | Eliminates paid AWS Glue Crawlers (DPU-hour charges) and manual `MSCK REPAIR TABLE` runs while enabling instant partition pruning in Athena. |
| **FinOps Guardrails** | Athena Workgroup `100 MB` per-query scan cap, S3 Lifecycle rules (`raw/` 30d, `athena-results/` 7d, multipart abort 7d), CloudWatch Logs 14d retention | Hard cost boundaries baked into Terraform rather than relying on manual cleanup. |
| **Security (Least Privilege)** | Scoped IAM Execution Role ([iam.tf](infra/terraform/iam.tf)), `Block Public Access = ON`, `SSE-S3 (AES256)` | Lambda uses temporary STS credentials and can **only** call `s3:PutObject` on `raw/*` & `processed/*` plus write to its own CloudWatch Log Group. Zero static keys in code. |
| **Lightweight Packaging** | Official `AWSSDKPandas-Python312` Lambda Layer (`pyarrow`) + cross-platform wheel builder ([build_lambda_zip.py](scripts/build_lambda_zip.py)) | Produces a `3.47 MB` Linux `x86_64` zip from Windows/Linux and writes Parquet **in-memory** (`pyarrow.BufferOutputStream`) with zero `/tmp` dependency. |

---

## Real-World Data Quality Challenges Solved

1. **Silent Schema Drift Recovered via `raw/` Layer (`proMerchant` bug):** During live soak testing, Binance P2P returned `proMerchant` as a JSON object (`{"merchantLogo": ...}`) instead of a boolean for a Pro Merchant listing, causing 1 row/run to be skipped. Because `raw/` JSON snapshots were preserved immutably, the Pydantic coercer in [schemas.py](src/p2p_analytics/schemas.py) was fixed and 100% of historical runs were cleanly reprocessed into Parquet.
2. **Promoted Ads Inverting Market Spreads:** Binance P2P places promoted ads (`privilegeType != null`) at rank `#1` with outlier prices/limits. The transformer preserves them flagged with `is_promoted = True` while computing organic reference spreads (`snapshot_best_ask`, `snapshot_best_bid`) exclusively from organic ads.
3. **Taker vs. Maker Side Inversion:** Requesting `tradeType="BUY"` returns advertiser records labeled `adv.tradeType="SELL"`. All three perspectives are persisted explicitly (`request_side`, `quote_side`, `adv_trade_type`) to eliminate downstream SQL ambiguity.
4. **Incomplete Quotes (`ask=0` / `bid=0`) in Multi-Exchange Feed:** Certain exchanges return one-sided zero prices. Rows are tagged `is_valid_two_sided = False` with `NULL` spreads instead of throwing division-by-zero errors or poisoning averages with `-100%`.
5. **Partial-Failure Isolation:** Binance P2P and CriptoYa run in isolated error domains inside [pipeline.py](src/p2p_analytics/pipeline.py). If one API rate-limits or times out, the other still persists cleanly (`status = "PARTIAL_SUCCESS"`).
6. **Explicit PyArrow Schemas (`timestamp[us, tz=UTC]`):** Prevents Athena/Glue type drift when optional columns arrive completely `null` in a given batch.

---

## Estimated Monthly AWS Cost (`sa-east-1`, 15-min schedule)

| Service | Usage (~2,880 runs / month) | Estimated Cost |
| :--- | :--- | ---: |
| **AWS Lambda** | 2,880 invocations (~512 MB, ~2–4 s/run) | **USD 0.00** *(Always Free)* |
| **Amazon EventBridge** | 2,880 scheduled triggers (`rate(15 minutes)`) | **USD 0.00** |
| **Amazon S3** | ~350–600 MB/month (JSON + Snappy Parquet) + ~11.5k `PUT` | **~USD 0.06 – 0.12** |
| **AWS Glue Data Catalog** | 2 external tables with Partition Projection (0 Crawlers) | **USD 0.00** |
| **Amazon Athena** | ~100 partition-pruned Parquet queries/month | **~USD 0.01 – 0.05** |
| **CloudWatch Logs** | Structured JSON logs with 14-day retention | **USD 0.00** *(Free Tier)* |
| **Total Estimated** | | **< USD 0.20 / month** |

---

## Repository Structure

```text
.
├── src/p2p_analytics/
│   ├── config.py                  # Typed env-var configuration (local vs. S3 backend)
│   ├── logging_utils.py           # Structured JSON logger (CloudWatch Logs Insights ready)
│   ├── schemas.py                 # Pydantic contracts, schema drift detection & PyArrow schemas
│   ├── pipeline.py                # Decoupled orchestrator shared by CLI & AWS Lambda
│   ├── lambda_handler.py          # AWS Lambda entrypoint
│   ├── clients/
│   │   ├── http.py                # Strict timeouts, User-Agent, exponential backoff & HTTP 451 guard
│   │   ├── binance_p2p.py         # Multi-page Binance P2P client with cross-page deduplication
│   │   └── criptoya.py            # CriptoYa multi-exchange quotes & fallback client
│   ├── transform/
│   │   ├── orderbook.py           # p2p_orderbook normalization, organic spread & liquidity metrics
│   │   └── quotes.py              # exchange_quotes normalization & cross-venue arbitrage gaps
│   └── storage/
│       ├── base.py                # Storage protocol & Hive-partitioned key generator
│       ├── local.py               # Atomic local disk backend (tmp -> os.replace)
│       └── s3.py                  # In-memory boto3 S3 backend (zero /tmp writes)
├── infra/terraform/               # Modular IaC: s3.tf, iam.tf, lambda.tf, glue_athena.tf, eventbridge.tf
├── analytics/
│   ├── athena_queries.sql         # Starter Athena SQL (organic spreads, UNNEST payment methods, Spot vs P2P)
│   └── dashboard.py               # Streamlit + Plotly analytics dashboard with CloudWatch telemetry tail
├── web/                           # Lightweight static ECharts dashboard (index.html + gold JSON payload)
├── scripts/
│   ├── run_local_ingest.py        # Single live local ingestion run
│   ├── run_local_collector.py     # Local scheduled collector for soak testing
│   ├── reprocess_raw_local.py     # Rebuilds Parquet from immutable raw/ JSON
│   ├── inspect_parquet.py         # Quick Parquet schema & sample inspector
│   ├── export_excel_report.py     # Multi-sheet Excel analytical report generator
│   ├── build_dashboard_data.py    # Aggregates Parquet snapshots into Gold JSON for web/index.html
│   ├── position_calculator.py     # Live filtered-segment orderbook & P2P-vs-Spot spread CLI
│   ├── build_lambda_zip.py        # Cross-platform Linux x86_64 Lambda zip builder
│   └── render_architecture_diagrams.py # Reproducible HTML/SVG -> 2x PNG diagram generator
├── tests/                         # 22 unit tests using real-payload fixtures & mocks
└── docs/diagrams/                 # Rendered architecture diagrams
```

---

## Quick Start

### 1. Local Development & Unit Tests

```bash
python -m venv .venv
# Windows: .\.venv\Scripts\Activate.ps1  |  Linux/macOS: source .venv/bin/activate

pip install -r requirements-dev.txt
pip install -e .

# Run full unit test suite (22 tests)
pytest

# Run a single live ingestion locally (writes to data/raw/ and data/processed/)
python scripts/run_local_ingest.py

# Optional: launch local Streamlit + Plotly analytics dashboard
pip install -r requirements-dashboard.txt
streamlit run analytics/dashboard.py

# Optional: rebuild static web/index.html gold JSON payload from local Parquet snapshots
python scripts/build_dashboard_data.py
```

### 2. Deploy to AWS (`sa-east-1`) with Terraform

```bash
# 1. Build Linux x86_64 Lambda deployment package (~3.5 MB)
python scripts/build_lambda_zip.py

# 2. Provision S3, IAM, Lambda, CloudWatch, Glue Catalog, Athena & EventBridge
cd infra/terraform
terraform init
terraform plan
terraform apply

# Pause automatic ingestion without destroying resources:
terraform apply -var="schedule_enabled=false"

# Clean teardown:
terraform destroy
```

### 3. Query in Amazon Athena

Select the **`p2p-liquidity-analytics-dev`** Workgroup and **`p2p_liquidity_analytics_dev`** database in `sa-east-1`, then run any query from [analytics/athena_queries.sql](analytics/athena_queries.sql) (always filtering on `year`, `month`, `day` for partition pruning):
- Hourly organic P2P spread & Top-100 liquidity evolution
- Payment-method liquidity & pricing breakdown via `CROSS JOIN UNNEST(payment_methods)`
- Cross-venue spread comparison between Binance P2P, Binance Spot, and local Argentine exchanges

---

## Author

**Matias Gonzalez Balbi** — Data Engineer (AWS • Python • SQL • Terraform)  
[LinkedIn](https://www.linkedin.com/in/matiasgonzalezb) • [GitHub](https://github.com/matignzbalbi)
