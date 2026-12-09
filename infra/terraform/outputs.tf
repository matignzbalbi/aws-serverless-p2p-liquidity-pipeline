# Valores que Terraform imprime al terminar `terraform apply`.

output "aws_account_id" {
  description = "ID de tu cuenta de AWS."
  value       = data.aws_caller_identity.current.account_id
}

output "aws_region" {
  description = "Región activa del despliegue."
  value       = var.aws_region
}

output "datalake_bucket_name" {
  description = "Nombre del bucket S3 del Data Lake creado en Etapa 1."
  value       = aws_s3_bucket.datalake.id
}

output "datalake_bucket_arn" {
  description = "ARN único del bucket S3 (usado en el IAM Role de Lambda)."
  value       = aws_s3_bucket.datalake.arn
}

output "lambda_function_name" {
  description = "Nombre de la función AWS Lambda desplegada en Etapa 2."
  value       = aws_lambda_function.ingest.function_name
}

output "lambda_role_arn" {
  description = "ARN del IAM Execution Role de mínimo privilegio de Lambda."
  value       = aws_iam_role.lambda_ingest.arn
}

output "cloudwatch_log_group_name" {
  description = "Nombre del Log Group en CloudWatch donde verás los JSON logs."
  value       = aws_cloudwatch_log_group.lambda_ingest.name
}

output "glue_database_name" {
  description = "Base de datos en AWS Glue Data Catalog."
  value       = aws_glue_catalog_database.p2p_analytics.name
}

output "athena_workgroup_name" {
  description = "Workgroup de Amazon Athena (seleccionar este workgroup en la consola de Athena)."
  value       = aws_athena_workgroup.p2p_analytics.name
}

output "eventbridge_rule_name" {
  description = "Nombre de la regla programada en Amazon EventBridge."
  value       = aws_cloudwatch_event_rule.ingest_schedule.name
}

output "eventbridge_schedule" {
  description = "Expresión de frecuencia activa en EventBridge."
  value       = "${aws_cloudwatch_event_rule.ingest_schedule.schedule_expression} (${aws_cloudwatch_event_rule.ingest_schedule.state})"
}
