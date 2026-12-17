# Variables configurables del stack.
# Permiten cambiar nombres, región o retención sin tocar la lógica de cada recurso.

variable "aws_region" {
  description = "Región de AWS donde se despliega el pipeline (OBLIGATORIO sa-east-1 o eu-central-1; evitar us-east-1 por bloqueos HTTP 451 de Binance)."
  type        = string
  default     = "sa-east-1"

  validation {
    condition     = !contains(["us-east-1", "us-east-2", "us-west-1", "us-west-2"], var.aws_region)
    error_message = "No despliegues en regiones de EE. UU. (us-*): Binance P2P suele bloquear esas IPs con HTTP 451. Usa sa-east-1 o eu-central-1."
  }
}

variable "aws_profile" {
  description = "Nombre del perfil configurado en AWS CLI (~/.aws/credentials)."
  type        = string
  default     = "p2p-dev"
}

variable "project_name" {
  description = "Prefijo base para nombrar recursos y tags."
  type        = string
  default     = "p2p-liquidity-analytics"
}

variable "environment" {
  description = "Entorno de despliegue (dev, prod)."
  type        = string
  default     = "dev"
}

variable "raw_retention_days" {
  description = "Cantidad de días que se conservan los JSON crudos (.json.gz) en raw/ antes de expirar automáticamente."
  type        = number
  default     = 30
}

variable "athena_results_retention_days" {
  description = "Cantidad de días que se conservan los archivos temporales de consultas Athena en athena-results/."
  type        = number
  default     = 7
}

# --- Etapa 2: AWS Lambda + CloudWatch ---

variable "aws_sdk_pandas_layer_arn" {
  description = "ARN oficial del Lambda Layer AWSSDKPandas-Python312 (provee pyarrow para Linux x86_64 en sa-east-1)."
  type        = string
  default     = "arn:aws:lambda:sa-east-1:336392948345:layer:AWSSDKPandas-Python312:32"
}

variable "lambda_memory_mb" {
  description = "Memoria RAM asignada a AWS Lambda en MB (más RAM también otorga más CPU proporcional)."
  type        = number
  default     = 512
}

variable "lambda_timeout_seconds" {
  description = "Timeout máximo de ejecución de la Lambda en segundos."
  type        = number
  default     = 60
}

variable "log_retention_days" {
  description = "Días de retención de los logs estructurados en CloudWatch Logs."
  type        = number
  default     = 14
}

variable "asset" {
  description = "Activo cripto a monitorear."
  type        = string
  default     = "USDT"
}

variable "fiat" {
  description = "Moneda fiat a monitorear."
  type        = string
  default     = "ARS"
}

variable "binance_p2p_rows" {
  description = "Anuncios por página (BUY/SELL) consultados en Binance P2P (20 = tamaño nativo web)."
  type        = number
  default     = 20
}

variable "binance_p2p_pages" {
  description = "Cantidad de páginas por lado (BUY/SELL) a consultar en Binance P2P (5 x 20 = Top 100 BUY + Top 100 SELL)."
  type        = number
  default     = 5
}

variable "binance_p2p_publisher_type" {
  description = "Filtro de anunciante en Binance P2P ('all' incluye merchants y NO merchants; 'merchant' solo verificados)."
  type        = string
  default     = "all"
}

variable "criptoya_volume" {
  description = "Volumen de referencia (en ASSET) consultado en CriptoYa."
  type        = number
  default     = 500
}

# --- Etapa 4: Amazon EventBridge ---

variable "schedule_expression" {
  description = "Frecuencia de ejecución automática en Amazon EventBridge (ej. 'rate(15 minutes)' o 'rate(5 minutes)')."
  type        = string
  default     = "rate(15 minutes)"
}

variable "schedule_enabled" {
  description = "Permite activar (true) o pausar (false) la recolección automática sin destruir recursos."
  type        = bool
  default     = true
}
