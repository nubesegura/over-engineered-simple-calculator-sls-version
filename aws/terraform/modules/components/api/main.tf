module "rest_api" {
  source = "git::https://github.com/nubesegura/nubesegura-terraform-modules.git//blocks/aws/rest-api?ref=v1.0.0"

  context     = var.context
  region_code = var.region_code
  env_type    = var.env_type

  routes               = var.routes
  base_paths           = var.base_paths
  authorizer_name      = var.authorizer_name
  cognito_user_pool_id = var.cognito_user_pool_id
  validator_name       = var.validator_name
  model                = var.model
  cors_allow_origin    = var.cors_allow_origin
  throttling           = var.throttling
  tracing              = var.enable_xray
  log_retention_days   = var.log_retention_days
  domain_name          = var.domain_name
  certificate_ssm_name = var.certificate_ssm_name
  web_acl_arn          = var.web_acl_arn
  alarm_topic_arn      = var.alarm_topic_arn
  client_error_alarm   = var.protection_profile == "disposable" ? null : var.client_error_alarm
  published_parameters = var.published_parameters
}
