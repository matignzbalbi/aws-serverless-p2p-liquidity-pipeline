# Configuración del motor Terraform y del proveedor de AWS.
# Este archivo le dice a Terraform:
#  1) Qué versión mínima de Terraform y del plugin de AWS necesita.
#  2) En qué región (sa-east-1) y con qué perfil local (p2p-dev) conectarse.
#  3) Qué etiquetas (tags) aplicar automáticamente a TODOS los recursos que creemos.

terraform {
  required_version = ">= 1.6.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region  = var.aws_region
  profile = var.aws_profile

  default_tags {
    tags = {
      Project     = var.project_name
      Environment = var.environment
      ManagedBy   = "Terraform"
    }
  }
}
