# API unit: the REST API, its stage, custom domain and alarms. Counterpart of the API part of the AppStack
# nested stack. Routes are declared here and the block renders the OpenAPI definition.
locals {
  env_vars = read_terragrunt_config(find_in_parent_folders("env.hcl"))
  naming   = read_terragrunt_config("${dirname(find_in_parent_folders("root.hcl"))}/naming.hcl")
  env      = local.env_vars.locals.env
  context  = local.naming.locals.context

  mock_commands = get_env("TG_ALLOW_MOCKS", "false") == "true" ? ["validate", "plan", "show"] : ["validate"]
  mock_account  = format("%012d", 0)
  mock_region   = local.env_vars.locals.aws_region
}

terraform {
  source = "${get_repo_root()}/aws/terraform//modules/components/api"
}

dependency "messaging" {
  config_path = "../../platform/messaging"

  mock_outputs_allowed_terraform_commands = local.mock_commands
  mock_outputs = {
    error_topic_arn = format("arn:aws:sns:%s:%s:mock-topic", local.mock_region, local.mock_account)
  }
}

dependency "functions" {
  config_path = "../../services/functions"

  mock_outputs_allowed_terraform_commands = local.mock_commands
  mock_outputs = {
    functions = { for n in ["calc-add", "calc-sub", "calc-mul", "calc-div", "history-reader"] : n => {
      function_name    = "mock-${n}"
      alias_invoke_arn = format("arn:aws:apigateway:%s:lambda:path/2015-03-31/functions/arn:aws:lambda:%s:%s:function:mock-%s:live/invocations", local.mock_region, local.mock_region, local.mock_account, n)
    } }
  }
}

inputs = {
  base_paths        = ["/api/sls/v1", "/api/v1", ""]
  cors_allow_origin = local.env_vars.locals.cors_allow_origin
  enable_xray       = local.env_vars.locals.enable_xray

  log_retention_days = local.env_vars.locals.log_retention_days
  alarm_topic_arn    = dependency.messaging.outputs.error_topic_arn

  throttling = {
    rate_limit  = local.env_vars.locals.api_throttling_rate_limit
    burst_limit = local.env_vars.locals.api_throttling_burst_limit
  }

  # Cognito user pool of the authorizer (GitHub variable COGNITO_USER_POOL_ID).
  authorizer_name      = "CognitoAuth"
  cognito_user_pool_id = local.env_vars.locals.cognito_user_pool_id

  # Shape validation at the edge; types and business rules belong to the inbound adapter.
  validator_name = "body-only"
  model = {
    name   = "calculationrequest"
    schema = jsonencode({ type = "object", required = ["a", "b"], properties = { a = {}, b = {} } })
  }

  domain_name          = local.env_vars.locals.api_domain_name
  certificate_ssm_name = "/${local.context}/${local.env}/api-certificate-arn"

  # Only an association is kept, never the web ACL itself (owned by the account baseline); none today.
  web_acl_arn = ""

  # The component creates the 4XX alarm outside the disposable profile.
  client_error_alarm = {
    threshold      = 300
    period_seconds = 300
    description    = "API Gateway returned a high number of 4XX responses"
  }

  published_parameters = {
    "/${local.context}/${local.env}/api-backends/sls/dns-name" = {
      description = "Regional domain name of the sls API custom domain"
      attribute   = "dns_name"
    }
    "/${local.context}/${local.env}/api-backends/sls/hosted-zone-id" = {
      description = "Regional hosted zone id of the sls API custom domain"
      attribute   = "hosted_zone_id"
    }
  }

  routes = {
    add = {
      method        = "POST"
      path          = "add"
      invoke_arn    = dependency.functions.outputs.functions["calc-add"].alias_invoke_arn
      function_name = dependency.functions.outputs.functions["calc-add"].function_name
      validate_body = true
    }
    sub = {
      method        = "POST"
      path          = "sub"
      invoke_arn    = dependency.functions.outputs.functions["calc-sub"].alias_invoke_arn
      function_name = dependency.functions.outputs.functions["calc-sub"].function_name
      validate_body = true
    }
    mul = {
      method        = "POST"
      path          = "mul"
      invoke_arn    = dependency.functions.outputs.functions["calc-mul"].alias_invoke_arn
      function_name = dependency.functions.outputs.functions["calc-mul"].function_name
      validate_body = true
    }
    div = {
      method        = "POST"
      path          = "div"
      invoke_arn    = dependency.functions.outputs.functions["calc-div"].alias_invoke_arn
      function_name = dependency.functions.outputs.functions["calc-div"].function_name
      validate_body = true
    }
    history = {
      method        = "GET"
      path          = "history"
      invoke_arn    = dependency.functions.outputs.functions["history-reader"].alias_invoke_arn
      function_name = dependency.functions.outputs.functions["history-reader"].function_name
    }
  }
}
