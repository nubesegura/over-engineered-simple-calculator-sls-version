# PROD environment configuration. Every difference between environments lives in
# env.hcl; the units and common are identical for dev and prod. Each environment is
# deployed to its own AWS account: the GitHub environment of the branch decides which
# role (and therefore which account) the deployment assumes.
locals {
  env        = "prod"
  aws_region = "us-east-2"

  # Local (untracked) secrets.yml next to this file, used only when running Terragrunt
  # by hand; the deploy workflow passes the values as environment variables.
  local_secrets = try(yamldecode(file("${dirname(find_in_parent_folders("env.hcl"))}/secrets.yml")), {})

  # --- Security ---
  # KMS pending-deletion window (KMS.3: 30 days in prod).
  kms_deletion_window_days = 30

  # --- DynamoDB (history table, on-demand capacity) ---
  # Continuous backups (PITR, 35 days), AWS Backup and deletion protection.
  table_point_in_time_recovery = true
  table_deletion_protection    = true
  table_backup_enabled         = true
  table_backup_retention_days  = 35
  table_contributor_insights   = true

  # --- Messaging ---
  event_archive_retention_days = 30

  # --- Observability ---
  # X-Ray on: Lambdas (Active + Powertools Tracer) and the API Gateway stage.
  enable_xray        = true
  log_retention_days = 90

  # --- API Gateway ---
  cors_allow_origin          = "https://over-engineered-simple-calculator.nube-segura.com"
  api_throttling_rate_limit  = 50
  api_throttling_burst_limit = 100
  # The API Gateway CloudWatch role is one setting per account and region; every
  # environment has its own account, so each one manages it.
  apigw_manage_account_cloudwatch_role = true

  # Cognito user pool (created by another repository) whose ID tokens the API accepts.
  # GitHub environment variables COGNITO_USER_POOL_ID and COGNITO_APP_CLIENT_ID.
  cognito_user_pool_id  = get_env("COGNITO_USER_POOL_ID", try(local.local_secrets.COGNITO_USER_POOL_ID, ""))
  cognito_app_client_id = get_env("COGNITO_APP_CLIENT_ID", try(local.local_secrets.COGNITO_APP_CLIENT_ID, ""))

  # Custom domain: the API is only reachable through it in prod.
  # The hosted zone (GitHub environment variable ROUTE53_ZONE_ID) must live in this
  # environment's account.
  api_domain_name = "api.over-engineered-simple-calculator.nube-segura.com"
  route53_zone_id = get_env("ROUTE53_ZONE_ID", try(local.local_secrets.ROUTE53_ZONE_ID, ""))

  # WAF on the API stage.
  enable_waf              = true
  waf_rate_limit_per_5min = 1000

  # --- Alerts ---
  # GitHub environment secret SUPPORT_EMAIL.
  alert_email = get_env("SUPPORT_EMAIL", try(local.local_secrets.SUPPORT_EMAIL, "alerts-prod@example.com"))
}
