locals {
  runtime      = "python3.14"
  architecture = "arm64"

  # Digest of the settings that shape the functions: the same eight inputs and the same canonical JSON as the
  # CloudFormation build step (cfn_build.compute_digest), so a settings-only change gives a new value in both tools.
  # jsonencode sorts the keys and writes no spaces, as json.dumps(sort_keys=True, separators=(",", ":")) does.
  config_digest = substr(sha256(jsonencode({
    EnvironmentType         = var.env_type
    Context                 = var.context
    StrippedRegion          = var.region_code
    CorsAllowOrigin         = var.cors_allow_origin
    EnableXRay              = tostring(var.enable_xray)
    PermissionsBoundaryName = var.permissions_boundary_name
    CognitoUserPoolId       = var.cognito_user_pool_id
    CognitoAppClientId      = var.cognito_app_client_id
  })), 0, 10)

  # Variables derived from the inputs of this component; the rest of the shared set comes from common_environment.
  derived_environment = {
    ENVIRONMENT               = var.env_type
    CORS_ALLOW_ORIGIN         = var.cors_allow_origin
    COGNITO_APP_CLIENT_ID     = var.cognito_app_client_id
    POWERTOOLS_TRACE_DISABLED = var.enable_xray ? "false" : "true"
    CONFIG_DIGEST             = local.config_digest
  }
}

module "layer" {
  source = "git::https://github.com/nubesegura/nubesegura-terraform-modules.git//blocks/aws/lambda-layer?ref=v1.0.0"

  context     = var.context
  region_code = var.region_code
  env_type    = var.env_type

  descriptor    = "base"
  description   = var.layer_description
  artifact      = { bucket = var.artifact_bucket, key = var.layer_artifact.key, sha256_b64 = var.layer_artifact.sha256_b64 }
  runtimes      = [local.runtime]
  architectures = [local.architecture]
}

module "function" {
  source   = "git::https://github.com/nubesegura/nubesegura-terraform-modules.git//blocks/aws/lambda-function?ref=v1.0.0"
  for_each = var.functions

  context     = var.context
  region_code = var.region_code
  env_type    = var.env_type

  service                   = each.key
  handler                   = each.value.handler
  timeout_s                 = each.value.timeout_s
  runtime                   = local.runtime
  architecture              = local.architecture
  memory_mb                 = each.value.memory_mb
  environment               = merge(var.common_environment, local.derived_environment, each.value.environment)
  statements                = each.value.statements
  layers                    = [module.layer.layer_version_arn]
  tracing                   = var.enable_xray
  log_retention_days        = var.log_retention_days
  permissions_boundary_name = var.permissions_boundary_name
  artifact                  = { bucket = var.artifact_bucket, key = each.value.artifact.key, sha256_b64 = each.value.artifact.sha256_b64 }
  sqs_source                = each.value.sqs_source
  alarm_topic_arn           = var.alarm_topic_arn
}
