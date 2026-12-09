# ==============================================================================
# ETAPA 3: AWS GLUE DATA CATALOG + AMAZON ATHENA (CON PARTITION PROJECTION)
# ==============================================================================
# - Glue Data Catalog define el esquema de tus archivos Parquet en S3 sin mover
#   ni duplicar datos (schema-on-read).
# - Partition Projection le dice a Athena cómo calcular las rutas year/month/day
#   en memoria, eliminando la necesidad de pagar AWS Glue Crawlers o correr
#   MSCK REPAIR TABLE.
# - El Workgroup de Athena fija un tope de seguridad de 100 MB escaneados por
#   consulta (buena práctica FinOps / DEA-C01) y guarda los resultados en
#   athena-results/ (que expira a los 7 días según s3.tf).

locals {
  glue_database_name = replace("${var.project_name}_${var.environment}", "-", "_")
  athena_workgroup   = "${var.project_name}-${var.environment}"
}

resource "aws_glue_catalog_database" "p2p_analytics" {
  name        = local.glue_database_name
  description = "Data Catalog for Binance P2P orderbook and CriptoYa exchange quotes (USDT/ARS)."
}

resource "aws_athena_workgroup" "p2p_analytics" {
  name          = local.athena_workgroup
  description   = "Serverless SQL analytics workgroup with 100 MB per-query cost guardrail."
  force_destroy = var.environment == "dev"

  configuration {
    enforce_workgroup_configuration    = true
    publish_cloudwatch_metrics_enabled = true
    bytes_scanned_cutoff_per_query     = 104857600 # 100 MB max per query

    result_configuration {
      output_location = "s3://${aws_s3_bucket.datalake.id}/athena-results/"

      encryption_configuration {
        encryption_option = "SSE_S3"
      }
    }
  }
}

# ------------------------------------------------------------------------------
# Tabla 1: p2p_orderbook (Binance P2P BUY/SELL enriquecido)
# ------------------------------------------------------------------------------
resource "aws_glue_catalog_table" "p2p_orderbook" {
  name          = "p2p_orderbook"
  database_name = aws_glue_catalog_database.p2p_analytics.name
  table_type    = "EXTERNAL_TABLE"
  description   = "Normalized Binance P2P orderbook snapshots with organic spread and liquidity metrics."

  parameters = {
    "EXTERNAL"                  = "TRUE"
    "classification"            = "parquet"
    "parquet.compression"       = "SNAPPY"
    "projection.enabled"        = "true"
    "projection.year.type"      = "integer"
    "projection.year.range"     = "2025,2030"
    "projection.year.digits"    = "4"
    "projection.month.type"     = "integer"
    "projection.month.range"    = "1,12"
    "projection.month.digits"   = "2"
    "projection.day.type"       = "integer"
    "projection.day.range"      = "1,31"
    "projection.day.digits"     = "2"
    "storage.location.template" = "s3://${aws_s3_bucket.datalake.id}/processed/dataset=p2p_orderbook/year=$${year}/month=$${month}/day=$${day}/"
  }

  partition_keys {
    name = "year"
    type = "string"
  }
  partition_keys {
    name = "month"
    type = "string"
  }
  partition_keys {
    name = "day"
    type = "string"
  }

  storage_descriptor {
    location      = "s3://${aws_s3_bucket.datalake.id}/processed/dataset=p2p_orderbook/"
    input_format  = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetInputFormat"
    output_format = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetOutputFormat"

    ser_de_info {
      name                  = "parquet-serde"
      serialization_library = "org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe"
      parameters = {
        "serialization.format" = "1"
      }
    }

    columns {
      name = "run_id"
      type = "string"
    }
    columns {
      name = "ingestion_ts_utc"
      type = "timestamp"
    }
    columns {
      name = "asset"
      type = "string"
    }
    columns {
      name = "fiat"
      type = "string"
    }
    columns {
      name = "publisher_filter"
      type = "string"
    }
    columns {
      name = "request_side"
      type = "string"
    }
    columns {
      name = "quote_side"
      type = "string"
    }
    columns {
      name = "adv_trade_type"
      type = "string"
    }
    columns {
      name = "rank"
      type = "int"
    }
    columns {
      name = "total_market_ads"
      type = "int"
    }
    columns {
      name = "adv_no"
      type = "string"
    }
    columns {
      name = "price"
      type = "double"
    }
    columns {
      name = "is_promoted"
      type = "boolean"
    }
    columns {
      name = "privilege_type"
      type = "int"
    }
    columns {
      name = "classify"
      type = "string"
    }
    columns {
      name = "is_tradable"
      type = "boolean"
    }
    columns {
      name = "surplus_amount"
      type = "double"
    }
    columns {
      name = "tradable_quantity"
      type = "double"
    }
    columns {
      name = "liquidity_ars"
      type = "double"
    }
    columns {
      name = "min_single_trans_amount_ars"
      type = "double"
    }
    columns {
      name = "max_single_trans_amount_ars"
      type = "double"
    }
    columns {
      name = "dynamic_max_single_trans_amount_ars"
      type = "double"
    }
    columns {
      name = "pay_time_limit_min"
      type = "int"
    }
    columns {
      name = "payment_methods"
      type = "array<string>"
    }
    columns {
      name = "payment_method_names"
      type = "array<string>"
    }
    columns {
      name = "payment_methods_csv"
      type = "string"
    }
    columns {
      name = "payment_method_count"
      type = "int"
    }
    columns {
      name = "advertiser_user_no"
      type = "string"
    }
    columns {
      name = "advertiser_nickname"
      type = "string"
    }
    columns {
      name = "advertiser_user_type"
      type = "string"
    }
    columns {
      name = "advertiser_month_orders"
      type = "int"
    }
    columns {
      name = "advertiser_month_finish_rate"
      type = "double"
    }
    columns {
      name = "advertiser_positive_rate"
      type = "double"
    }
    columns {
      name = "advertiser_pro_merchant"
      type = "boolean"
    }
    columns {
      name = "snapshot_best_ask"
      type = "double"
    }
    columns {
      name = "snapshot_best_bid"
      type = "double"
    }
    columns {
      name = "snapshot_mid_price"
      type = "double"
    }
    columns {
      name = "snapshot_spread_abs_ars"
      type = "double"
    }
    columns {
      name = "snapshot_spread_pct"
      type = "double"
    }
    columns {
      name = "price_vs_mid_pct"
      type = "double"
    }
  }
}

# ------------------------------------------------------------------------------
# Tabla 2: exchange_quotes (CriptoYa + spreads + brechas vs Binance P2P)
# ------------------------------------------------------------------------------
resource "aws_glue_catalog_table" "exchange_quotes" {
  name          = "exchange_quotes"
  database_name = aws_glue_catalog_database.p2p_analytics.name
  table_type    = "EXTERNAL_TABLE"
  description   = "Normalized CriptoYa multi-exchange quotes with gross/net spreads and Binance P2P arbitrage gaps."

  parameters = {
    "EXTERNAL"                  = "TRUE"
    "classification"            = "parquet"
    "parquet.compression"       = "SNAPPY"
    "projection.enabled"        = "true"
    "projection.year.type"      = "integer"
    "projection.year.range"     = "2025,2030"
    "projection.year.digits"    = "4"
    "projection.month.type"     = "integer"
    "projection.month.range"    = "1,12"
    "projection.month.digits"   = "2"
    "projection.day.type"       = "integer"
    "projection.day.range"      = "1,31"
    "projection.day.digits"     = "2"
    "storage.location.template" = "s3://${aws_s3_bucket.datalake.id}/processed/dataset=exchange_quotes/year=$${year}/month=$${month}/day=$${day}/"
  }

  partition_keys {
    name = "year"
    type = "string"
  }
  partition_keys {
    name = "month"
    type = "string"
  }
  partition_keys {
    name = "day"
    type = "string"
  }

  storage_descriptor {
    location      = "s3://${aws_s3_bucket.datalake.id}/processed/dataset=exchange_quotes/"
    input_format  = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetInputFormat"
    output_format = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetOutputFormat"

    ser_de_info {
      name                  = "parquet-serde"
      serialization_library = "org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe"
      parameters = {
        "serialization.format" = "1"
      }
    }

    columns {
      name = "run_id"
      type = "string"
    }
    columns {
      name = "ingestion_ts_utc"
      type = "timestamp"
    }
    columns {
      name = "asset"
      type = "string"
    }
    columns {
      name = "fiat"
      type = "string"
    }
    columns {
      name = "query_volume_asset"
      type = "double"
    }
    columns {
      name = "exchange"
      type = "string"
    }
    columns {
      name = "is_p2p_exchange"
      type = "boolean"
    }
    columns {
      name = "quote_ts_utc"
      type = "timestamp"
    }
    columns {
      name = "quote_age_seconds"
      type = "double"
    }
    columns {
      name = "ask"
      type = "double"
    }
    columns {
      name = "total_ask"
      type = "double"
    }
    columns {
      name = "bid"
      type = "double"
    }
    columns {
      name = "total_bid"
      type = "double"
    }
    columns {
      name = "is_valid_two_sided"
      type = "boolean"
    }
    columns {
      name = "is_valid_total_two_sided"
      type = "boolean"
    }
    columns {
      name = "mid_price"
      type = "double"
    }
    columns {
      name = "spread_abs_ars"
      type = "double"
    }
    columns {
      name = "spread_pct"
      type = "double"
    }
    columns {
      name = "total_spread_abs_ars"
      type = "double"
    }
    columns {
      name = "total_spread_pct"
      type = "double"
    }
    columns {
      name = "ask_fee_pct"
      type = "double"
    }
    columns {
      name = "bid_fee_pct"
      type = "double"
    }
    columns {
      name = "binance_p2p_ref_ask"
      type = "double"
    }
    columns {
      name = "binance_p2p_ref_bid"
      type = "double"
    }
    columns {
      name = "arb_buy_p2p_sell_exchange_pct"
      type = "double"
    }
    columns {
      name = "arb_buy_exchange_sell_p2p_pct"
      type = "double"
    }
  }
}
