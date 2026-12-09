# ==============================================================================
# ETAPA 4: AMAZON EVENTBRIDGE (DISPARADOR AUTOMÁTICO CADA 15 MINUTOS)
# ==============================================================================
# - aws_cloudwatch_event_rule: regla programada (rate(15 minutes)) en EventBridge.
# - aws_cloudwatch_event_target: conecta la regla con tu función AWS Lambda.
# - aws_lambda_permission: "Resource-based policy" (concepto clave de examen AWS)
#   que autoriza ÚNICAMENTE a esta regla de EventBridge a invocar tu Lambda.
#
# Para pausar el piloto automático sin borrar nada:
#   terraform apply -var="schedule_enabled=false"

resource "aws_cloudwatch_event_rule" "ingest_schedule" {
  name                = "${var.project_name}-${var.environment}-ingest-schedule"
  description         = "Dispara periódicamente la ingesta de Binance P2P y CriptoYa hacia S3."
  schedule_expression = var.schedule_expression
  state               = var.schedule_enabled ? "ENABLED" : "DISABLED"
}

resource "aws_cloudwatch_event_target" "lambda_ingest" {
  rule      = aws_cloudwatch_event_rule.ingest_schedule.name
  target_id = "p2p-liquidity-ingest-lambda"
  arn       = aws_lambda_function.ingest.arn

  input = jsonencode({
    source  = "aws.events"
    trigger = "eventbridge-schedule"
  })
}

resource "aws_lambda_permission" "allow_eventbridge" {
  statement_id  = "AllowExecutionFromEventBridgeSchedule"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.ingest.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.ingest_schedule.arn
}
