# DEV environment configuration. Every difference between environments lives in
# env.hcl; the units and common are identical for dev and prod. Each environment is
# deployed to its own AWS account: the GitHub environment of the branch decides which
# role (and therefore which account) the deployment assumes.
locals {
  env        = "dev"
  aws_region = "us-east-2"

  # --- Security ---
  # Baseline permissions boundary that every role carries (owned by the account baseline).
  permissions_boundary_name = "iamp-useast2-baseline-boundary-org"

  # KMS pending-deletion window (KMS.3: 30 days in prod).
  kms_deletion_window_days = 7

  # --- DynamoDB (history table, on-demand capacity) ---
  # No continuous backups: dev is ephemeral.
  table_point_in_time_recovery = false
  table_deletion_protection    = false
  table_contributor_insights   = false

  # --- Messaging ---
  event_archive_retention_days = 14

  # --- Observability ---
  # X-Ray off in dev (no tracing cost).
  enable_xray        = false
  log_retention_days = 14

  # --- API Gateway ---
  cors_allow_origin          = "*"
  api_throttling_rate_limit  = 20
  api_throttling_burst_limit = 40

  # Runtime values (never written here): the Cognito user pool (created by another repository) whose ID tokens
  # the API accepts. GitHub environment variables COGNITO_USER_POOL_ID and COGNITO_APP_CLIENT_ID; no default,
  # a missing value stops the run. The support e-mail is not read by any HCL file (TF_VAR_alert_email only).
  cognito_user_pool_id  = get_env("COGNITO_USER_POOL_ID")
  cognito_app_client_id = get_env("COGNITO_APP_CLIENT_ID")

  # Custom domain: the API is only reachable through it in dev too.
  api_domain_name = "api.over-engineered-simple-calculator.dev.nube-segura.com"

  # Web ACL: owned by the account baseline; only an association is kept. null (dev) and "" (prod, as in
  # stacks.json) mean none. Not read yet (backlog IB-10): the API unit passes an empty web_acl_arn.
  web_acl_ssm_name = null
}
