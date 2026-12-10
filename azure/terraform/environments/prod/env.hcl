# PROD environment configuration for Azure.
locals {
  env             = "prod"
  subscription_id = get_env("ARM_SUBSCRIPTION_ID", "00000000-0000-0000-0000-000000000000")
  tenant_id       = get_env("ARM_TENANT_ID", "00000000-0000-0000-0000-000000000000")

  # Security & Cosmos DB
  cosmos_enable_multiple_write_locations = false
  cosmos_backup_retention_hours          = 720 # 30 days

  # Observability
  log_retention_days = 90

  # API & Ingress
  cors_allow_origin = "https://over-engineered-simple-calculator.nube-segura.com"
}
