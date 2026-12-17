# Infrastructure as Code — Terraform (`sa-east-1`)

Infraestructura serverless del pipeline desplegada de forma incremental con **Terraform** en **`sa-east-1` (São Paulo)** (con validación explícita en `variables.tf` que bloquea regiones de EE. UU. `us-*` para evitar HTTP 451 de Binance).

## Etapas de despliegue incremental
1. **Etapa 1 — Amazon S3 Data Lake (`s3.tf`):** bucket privado globalmente único, Block Public Access, SSE-S3 (`AES256`), Ownership Controls y Lifecycle Policies (`raw/` 30 días en `.json.gz`, `athena-results/` 7 días, limpieza de multipart uploads).
2. **Etapa 2 — IAM + AWS Lambda + CloudWatch (`iam.tf`, `lambda.tf`):** Role de mínimo privilegio, Lambda Python 3.12 con Layer oficial `AWSSDKPandas`, Log Group con retención de 14 días e invocación manual de prueba.
3. **Etapa 3 — AWS Glue Data Catalog + Amazon Athena (`glue_athena.tf`):** base de datos Glue y tablas externas con **Partition Projection** (costo \$0 en crawlers).
4. **Etapa 4 — Amazon EventBridge (`eventbridge.tf`):** regla programada cada 15 minutos en piloto automático.

## Comandos principales (desde `infra/terraform/`)

```powershell
terraform init
terraform plan
terraform apply
# Para borrar todo limpiamente cuando quieras:
terraform destroy
```
