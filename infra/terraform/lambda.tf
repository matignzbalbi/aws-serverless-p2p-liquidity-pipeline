# ==============================================================================
# ETAPA 2B: AMAZON CLOUDWATCH LOG GROUP + AWS LAMBDA (PYTHON 3.12 EN sa-east-1)
# ==============================================================================

locals {
  lambda_zip_path = "${path.module}/../../build/lambda_function.zip"
}

# Pre-creamos el Log Group con retención explícita de 14 días para evitar
# almacenar logs eternamente en CloudWatch (buena práctica FinOps / DEA-C01).
resource "aws_cloudwatch_log_group" "lambda_ingest" {
  name              = "/aws/lambda/${local.lambda_function_name}"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "ingest" {
  function_name = local.lambda_function_name
  description   = "Ingests USDT/ARS orderbook from Binance P2P + CriptoYa and writes raw JSON + processed Parquet to S3."
  role          = aws_iam_role.lambda_ingest.arn
  handler       = "p2p_analytics.lambda_handler.handler"
  runtime       = "python3.12"
  architectures = ["x86_64"]

  filename         = local.lambda_zip_path
  source_code_hash = filebase64sha256(local.lambda_zip_path)

  # Layer oficial de AWS con pyarrow compilado para Linux Python 3.12 en sa-east-1
  layers = [var.aws_sdk_pandas_layer_arn]

  memory_size = var.lambda_memory_mb
  timeout     = var.lambda_timeout_seconds

  # Nota: AWS_REGION es reservada y AWS Lambda la inyecta automáticamente como sa-east-1.
  environment {
    variables = {
      STORAGE_BACKEND                  = "s3"
      S3_BUCKET_NAME                   = aws_s3_bucket.datalake.id
      ASSET                            = var.asset
      FIAT                             = var.fiat
      BINANCE_P2P_ROWS                 = tostring(var.binance_p2p_rows)
      BINANCE_P2P_PAGES                = tostring(var.binance_p2p_pages)
      BINANCE_P2P_PUBLISHER_TYPE       = var.binance_p2p_publisher_type
      CRIPTOYA_VOLUME                  = tostring(var.criptoya_volume)
      BINANCE_INTER_SIDE_DELAY_SECONDS = "0.3"
      LOG_LEVEL                        = "INFO"
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.lambda_ingest,
    aws_iam_role_policy.lambda_ingest_least_privilege,
  ]
}
