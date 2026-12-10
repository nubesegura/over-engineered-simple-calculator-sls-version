# Lambdas WITHOUT access to the history table (calc-add/sub/mul/div).
# They only publish to EventBridge (calculations and internal errors). The ones that
# access the table use lambda-service-data.hcl.
locals {
  env_vars = read_terragrunt_config(find_in_parent_folders("env.hcl"))

  # The service name is the unit directory name (e.g. calc-add)
  service_name = basename(get_terragrunt_dir())

  repo_root   = get_repo_root()
  package_dir = "${local.repo_root}/aws/.build/lambdas/${local.service_name}"
}

terraform {
  source = "${local.repo_root}/aws/terraform/modules/lambda-service"

  # Copies handler + calculator_core into aws/.build/lambdas/<service> (without touching aws/src/)
  before_hook "package" {
    commands = ["plan", "apply", "destroy"]
    execute  = ["python", "${local.repo_root}/aws/scripts/package_lambda.py", local.service_name]
  }
}

dependency "security" {
  config_path = "../../platform/security"
  mock_outputs = {
    kms_key_arn = "arn:aws:kms:us-east-1:111122223333:key/mock-kms-key"
  }
}

dependency "messaging" {
  config_path = "../../platform/messaging"
  mock_outputs = {
    error_topic_arn = "arn:aws:sns:us-east-1:111122223333:mock-topic"
    event_bus_name  = "mock-bus"
    event_bus_arn   = "arn:aws:events:us-east-1:111122223333:event-bus/mock-bus"
  }
}

dependency "layers" {
  config_path = "../layers"
  mock_outputs = {
    layer_version_arns = {
      base = "arn:aws:lambda:us-east-1:111122223333:layer:mock-base:1"
    }
  }
}

inputs = {
  service_name       = local.service_name
  source_dir         = local.package_dir
  memory_size        = 256
  log_retention_days = local.env_vars.locals.log_retention_days
  enable_xray        = local.env_vars.locals.enable_xray

  # Third-party dependencies with pinned versions (aws/src/requirements.txt)
  layers = [dependency.layers.outputs.layer_version_arns["base"]]

  alarm_topic_arn = dependency.messaging.outputs.error_topic_arn
  kms_key_arn     = dependency.security.outputs.kms_key_arn

  environment_variables = {
    ENVIRONMENT             = local.env_vars.locals.env
    SERVICE_NAME            = local.service_name
    POWERTOOLS_SERVICE_NAME = local.service_name
    CORS_ALLOW_ORIGIN       = local.env_vars.locals.cors_allow_origin
    # Audience of the ID token the inbound adapter checks (not a secret).
    COGNITO_APP_CLIENT_ID = local.env_vars.locals.cognito_app_client_id
    EVENT_PUBLISHER       = "eventbridge"
    EVENT_BUS_NAME        = dependency.messaging.outputs.event_bus_name
    # Internal errors -> InternalErrorOccurred event -> rule -> SNS (modules/messaging)
    ERROR_NOTIFIER = "eventbridge"
  }

  iam_policy_statements = [
    {
      Effect   = "Allow"
      Action   = ["events:PutEvents"]
      Resource = [dependency.messaging.outputs.event_bus_arn]
    }
  ]
}
