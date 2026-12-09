# ==============================================================================
# ETAPA 2A: AWS IAM EXECUTION ROLE (MÍNIMO PRIVILEGIO PARA LAMBDA)
# ==============================================================================
# La función Lambda NO usa tus Access Keys ni permisos de administrador.
# Asume este Role temporalmente vía AWS STS y SOLO puede:
#  1) Subir objetos (s3:PutObject) dentro de raw/* y processed/* de TU bucket S3.
#  2) Escribir logs dentro de su propio Log Group de CloudWatch.

locals {
  lambda_function_name = "${var.project_name}-${var.environment}-ingest"
}

data "aws_iam_policy_document" "lambda_assume_role" {
  statement {
    sid     = "AllowLambdaServiceAssumeRole"
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "lambda_ingest" {
  name               = "${local.lambda_function_name}-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
  description        = "Least-privilege execution role for P2P liquidity ingestion Lambda."
}

data "aws_iam_policy_document" "lambda_ingest_permissions" {
  statement {
    sid     = "AllowS3DataLakeWriteOnly"
    effect  = "Allow"
    actions = ["s3:PutObject"]
    resources = [
      "${aws_s3_bucket.datalake.arn}/raw/*",
      "${aws_s3_bucket.datalake.arn}/processed/*",
    ]
  }

  statement {
    sid    = "AllowCloudWatchLogsWrite"
    effect = "Allow"
    actions = [
      "logs:CreateLogStream",
      "logs:PutLogEvents",
    ]
    resources = [
      "${aws_cloudwatch_log_group.lambda_ingest.arn}:*",
    ]
  }
}

resource "aws_iam_role_policy" "lambda_ingest_least_privilege" {
  name   = "${local.lambda_function_name}-policy"
  role   = aws_iam_role.lambda_ingest.id
  policy = data.aws_iam_policy_document.lambda_ingest_permissions.json
}
