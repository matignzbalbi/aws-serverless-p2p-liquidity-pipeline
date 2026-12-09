# ==============================================================================
# ETAPA 1: AMAZON S3 DATA LAKE (raw/ JSON + processed/ Parquet + athena-results/)
# ==============================================================================

# Consulta a AWS STS tu Account ID actual (ej. 123456789012) para construir un
# nombre de bucket 100% único a nivel mundial (requisito global de Amazon S3).
data "aws_caller_identity" "current" {}

locals {
  datalake_bucket_name = "${var.project_name}-${var.environment}-${data.aws_caller_identity.current.account_id}-${var.aws_region}"
}

# 1. Bucket S3 principal del Data Lake
resource "aws_s3_bucket" "datalake" {
  bucket = local.datalake_bucket_name

  # Permite que `terraform destroy` pueda borrar el bucket incluso si tiene
  # archivos adentro (muy útil en entornos de aprendizaje/dev; en prod va en false).
  force_destroy = var.environment == "dev"
}

# 2. Bloqueo total de acceso público (Regla #1 de seguridad en S3 / examen DEA-C01)
resource "aws_s3_bucket_public_access_block" "datalake" {
  bucket = aws_s3_bucket.datalake.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# 3. Propiedad de objetos moderna (desactiva ACLs legadas)
resource "aws_s3_bucket_ownership_controls" "datalake" {
  bucket = aws_s3_bucket.datalake.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

# 4. Encriptación en reposo SSE-S3 (AES-256, sin costo adicional)
resource "aws_s3_bucket_server_side_encryption_configuration" "datalake" {
  bucket = aws_s3_bucket.datalake.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# 5. Reglas de ciclo de vida (Lifecycle Policies) para mantener el costo cerca de $0
#    - raw/: los JSON crudos expiran a los 90 días (el histórico compacto vive en processed/ Parquet).
#    - athena-results/: archivos temporales de consultas SQL expiran a los 7 días.
#    - Subidas multiparte fallidas se limpian a los 7 días (buena práctica FinOps / DEA-C01).
resource "aws_s3_bucket_lifecycle_configuration" "datalake" {
  bucket = aws_s3_bucket.datalake.id

  rule {
    id     = "expire-raw-json"
    status = "Enabled"

    filter {
      prefix = "raw/"
    }

    expiration {
      days = var.raw_retention_days
    }
  }

  rule {
    id     = "expire-athena-query-results"
    status = "Enabled"

    filter {
      prefix = "athena-results/"
    }

    expiration {
      days = var.athena_results_retention_days
    }
  }

  rule {
    id     = "abort-incomplete-multipart-uploads"
    status = "Enabled"

    filter {}

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
}
