# API Gateway REST. Routes are declared here (`routes` map) and the module renders the
# OpenAPI definition. Changing an endpoint does not require touching the Lambda code.
locals {
  env_vars = read_terragrunt_config(find_in_parent_folders("env.hcl"))

  mock_invoke_arn = "arn:aws:apigateway:us-east-1:lambda:path/2015-03-31/functions/arn:aws:lambda:us-east-1:111122223333:function:mock:live/invocations"
}

terraform {
  source = "${get_repo_root()}/aws/terraform/modules/api-gateway"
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
  }
}

dependency "calc_add" {
  config_path = "../../services/calc-add"
  mock_outputs = {
    alias_invoke_arn = local.mock_invoke_arn
    function_name    = "mock-calc-add"
  }
}

dependency "calc_sub" {
  config_path = "../../services/calc-sub"
  mock_outputs = {
    alias_invoke_arn = local.mock_invoke_arn
    function_name    = "mock-calc-sub"
  }
}

dependency "calc_mul" {
  config_path = "../../services/calc-mul"
  mock_outputs = {
    alias_invoke_arn = local.mock_invoke_arn
    function_name    = "mock-calc-mul"
  }
}

dependency "calc_div" {
  config_path = "../../services/calc-div"
  mock_outputs = {
    alias_invoke_arn = local.mock_invoke_arn
    function_name    = "mock-calc-div"
  }
}

dependency "history_reader" {
  config_path = "../../services/history-reader"
  mock_outputs = {
    alias_invoke_arn = local.mock_invoke_arn
    function_name    = "mock-history-reader"
  }
}

inputs = {
  stage_name         = local.env_vars.locals.env
  base_paths         = ["/api/sls/v1", "/api/v1"]
  cors_allow_origin  = local.env_vars.locals.cors_allow_origin
  enable_xray        = local.env_vars.locals.enable_xray
  log_retention_days = local.env_vars.locals.log_retention_days
  kms_key_arn        = dependency.security.outputs.kms_key_arn
  alarm_topic_arn    = dependency.messaging.outputs.error_topic_arn

  throttling_rate_limit          = local.env_vars.locals.api_throttling_rate_limit
  throttling_burst_limit         = local.env_vars.locals.api_throttling_burst_limit
  manage_account_cloudwatch_role = local.env_vars.locals.apigw_manage_account_cloudwatch_role

  # Cognito user pool of the authorizer (ID of the pool; GitHub variable COGNITO_USER_POOL_ID).
  cognito_user_pool_id = local.env_vars.locals.cognito_user_pool_id

  # Custom domain only where env.hcl sets one (dev and prod).
  custom_domain = local.env_vars.locals.api_domain_name == null ? null : {
    domain_name = local.env_vars.locals.api_domain_name
    zone_id     = local.env_vars.locals.route53_zone_id
  }

  enable_waf              = local.env_vars.locals.enable_waf
  waf_rate_limit_per_5min = local.env_vars.locals.waf_rate_limit_per_5min

  routes = {
    add = {
      method                    = "POST"
      path                      = "add"
      invoke_arn                = dependency.calc_add.outputs.alias_invoke_arn
      function_name             = dependency.calc_add.outputs.function_name
      validate_calculation_body = true
    }
    sub = {
      method                    = "POST"
      path                      = "sub"
      invoke_arn                = dependency.calc_sub.outputs.alias_invoke_arn
      function_name             = dependency.calc_sub.outputs.function_name
      validate_calculation_body = true
    }
    mul = {
      method                    = "POST"
      path                      = "mul"
      invoke_arn                = dependency.calc_mul.outputs.alias_invoke_arn
      function_name             = dependency.calc_mul.outputs.function_name
      validate_calculation_body = true
    }
    div = {
      method                    = "POST"
      path                      = "div"
      invoke_arn                = dependency.calc_div.outputs.alias_invoke_arn
      function_name             = dependency.calc_div.outputs.function_name
      validate_calculation_body = true
    }
    history = {
      method        = "GET"
      path          = "history"
      invoke_arn    = dependency.history_reader.outputs.alias_invoke_arn
      function_name = dependency.history_reader.outputs.function_name
    }
  }
}
