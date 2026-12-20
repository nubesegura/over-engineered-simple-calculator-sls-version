# API component: rows A1-A10 and A12 as wired by the component (the resources are tested in the block). The dev unit
# runs the disposable profile (one alarm), the prod unit the strict profile (5XX and 4XX alarms).
mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "000000000000" }
  }
  mock_data "aws_region" {
    defaults = { region = "us-east-2" }
  }
  mock_data "aws_partition" {
    defaults = { partition = "aws", dns_suffix = "amazonaws.com" }
  }
  # Post-apply check (checks.tf): the custom domain is read back with the TLS 1.2 policy.
  mock_data "aws_api_gateway_domain_name" {
    defaults = { security_policy = "TLS_1_2" }
  }
  mock_data "aws_ssm_parameter" {
    defaults = { insecure_value = "arn:aws:acm:us-east-2:000000000000:certificate/00000000-0000-0000-0000-000000000000" }
  }
  mock_resource "aws_api_gateway_rest_api" {
    defaults = {
      id            = "a1b2c3d4e5"
      execution_arn = "arn:aws:execute-api:us-east-2:000000000000:a1b2c3d4e5"
    }
  }
  mock_resource "aws_cloudwatch_log_group" {
    defaults = { arn = "arn:aws:logs:us-east-2:000000000000:log-group:mock" }
  }
  mock_resource "aws_api_gateway_stage" {
    defaults = { arn = "arn:aws:apigateway:us-east-2::/restapis/a1b2c3d4e5/stages/dev" }
  }
  mock_resource "aws_api_gateway_domain_name" {
    defaults = {
      regional_domain_name = "d-example.execute-api.us-east-2.amazonaws.com"
      regional_zone_id     = "ZEXAMPLE0000"
    }
  }
}

variables {
  protection_profile   = "disposable"
  context              = "demo"
  region_code          = "useast2"
  env_type             = "dev"
  base_paths           = ["/api/sls/v1", "/api/v1", ""]
  authorizer_name      = "CognitoAuth"
  cognito_user_pool_id = "us-east-2_Example1"
  validator_name       = "body-only"
  cors_allow_origin    = "https://app.example.com"
  throttling           = { rate_limit = 20, burst_limit = 40 }
  enable_xray          = true
  log_retention_days   = 90
  domain_name          = "api.example.com"
  certificate_ssm_name = "/demo/dev/api-certificate-arn"
  alarm_topic_arn      = "arn:aws:sns:us-east-2:000000000000:sns-useast2-demo-internal-errors-dev"

  model = {
    name   = "calculationrequest"
    schema = "{\"type\":\"object\",\"required\":[\"a\",\"b\"],\"properties\":{\"a\":{},\"b\":{}}}"
  }

  routes = {
    add     = { method = "POST", path = "add", validate_body = true, function_name = "fnc-useast2-demo-calc-add-dev", invoke_arn = "arn:aws:apigateway:us-east-2:lambda:path/2015-03-31/functions/arn:aws:lambda:us-east-2:000000000000:function:fnc-useast2-demo-calc-add-dev:live/invocations" }
    sub     = { method = "POST", path = "sub", validate_body = true, function_name = "fnc-useast2-demo-calc-sub-dev", invoke_arn = "arn:aws:apigateway:us-east-2:lambda:path/2015-03-31/functions/arn:aws:lambda:us-east-2:000000000000:function:fnc-useast2-demo-calc-sub-dev:live/invocations" }
    mul     = { method = "POST", path = "mul", validate_body = true, function_name = "fnc-useast2-demo-calc-mul-dev", invoke_arn = "arn:aws:apigateway:us-east-2:lambda:path/2015-03-31/functions/arn:aws:lambda:us-east-2:000000000000:function:fnc-useast2-demo-calc-mul-dev:live/invocations" }
    div     = { method = "POST", path = "div", validate_body = true, function_name = "fnc-useast2-demo-calc-div-dev", invoke_arn = "arn:aws:apigateway:us-east-2:lambda:path/2015-03-31/functions/arn:aws:lambda:us-east-2:000000000000:function:fnc-useast2-demo-calc-div-dev:live/invocations" }
    history = { method = "GET", path = "history", function_name = "fnc-useast2-demo-history-reader-dev", invoke_arn = "arn:aws:apigateway:us-east-2:lambda:path/2015-03-31/functions/arn:aws:lambda:us-east-2:000000000000:function:fnc-useast2-demo-history-reader-dev:live/invocations" }
  }

  published_parameters = {
    "/demo/dev/api-backends/sls/dns-name"       = { description = "Regional domain name of the sls API custom domain", attribute = "dns_name" }
    "/demo/dev/api-backends/sls/hosted-zone-id" = { description = "Regional hosted zone id of the sls API custom domain", attribute = "hosted_zone_id" }
  }
}


run "names_and_routes" {
  command = apply

  assert {
    condition     = output.effective_settings.api_name == "apig-useast2-demo-dev" && output.effective_settings.disable_execute_api_endpoint == true
    error_message = "A1: name by formula, execute-api endpoint disabled"
  }
  assert {
    condition     = length(output.effective_settings.body.paths) == 15 && length(flatten([for p, ops in output.effective_settings.body.paths : [for m in keys(ops) : m if m != "options"]])) == 15 && length([for p, ops in output.effective_settings.body.paths : p if contains(keys(ops), "options")]) == 15
    error_message = "A2: 15 method routes plus 15 OPTIONS"
  }
  assert {
    condition     = length(output.effective_settings.permissions) == 15 && alltrue([for k, p in output.effective_settings.permissions : p.qualifier == "live"])
    error_message = "A5: 15 invoke permissions on the live alias"
  }
  assert {
    condition     = contains(keys(output.effective_settings.body.components.securitySchemes), "CognitoAuth") && contains(keys(output.effective_settings.body["x-amazon-apigateway-request-validators"]), "body-only") && contains(keys(output.effective_settings.body.components.schemas), "calculationrequest")
    error_message = "A3: authorizer, validator and model names"
  }
}

run "dev_has_the_5xx_alarm_only" {
  command = apply

  assert {
    condition     = join(",", keys(output.effective_settings.alarms)) == "api_5xx" && output.effective_settings.alarms.api_5xx.alarm_name == "alrm-useast2-demo-api-5xx-dev"
    error_message = "A10: a single 5XX alarm in the disposable profile"
  }
}

run "strict_has_5xx_and_4xx_alarms" {
  command = apply

  variables {
    protection_profile = "strict"
    cors_allow_origin  = "https://app.example.com"
    log_retention_days = 90
    client_error_alarm = { threshold = 300, period_seconds = 300, description = "API Gateway returned a high number of 4XX responses" }
  }

  assert {
    condition     = join(",", sort(keys(output.effective_settings.alarms))) == "api_4xx,api_5xx"
    error_message = "A10: 5XX and 4XX under the strict profile"
  }
  assert {
    condition     = output.effective_settings.alarms.api_4xx.alarm_description == "API Gateway returned a high number of 4XX responses" && output.effective_settings.alarms.api_4xx.threshold == 300 && output.effective_settings.alarms.api_4xx.period == 300
    error_message = "A10: 4XX alarm of the template"
  }
}

run "disposable_ignores_the_4xx_alarm" {
  command = apply

  variables {
    client_error_alarm = { threshold = 300, period_seconds = 300, description = "API Gateway returned a high number of 4XX responses" }
  }

  assert {
    condition     = join(",", keys(output.effective_settings.alarms)) == "api_5xx"
    error_message = "A10: the 4XX alarm is created outside the disposable profile only"
  }
}

run "contract_parameters" {
  command = apply

  assert {
    condition     = join(",", sort(keys(output.effective_settings.parameters))) == "/demo/dev/api-backends/sls/dns-name,/demo/dev/api-backends/sls/hosted-zone-id"
    error_message = "A8: parameter names"
  }
  assert {
    condition     = output.effective_settings.parameters["/demo/dev/api-backends/sls/dns-name"].description == "Regional domain name of the sls API custom domain" && output.effective_settings.parameters["/demo/dev/api-backends/sls/hosted-zone-id"].description == "Regional hosted zone id of the sls API custom domain" && alltrue([for k, p in output.effective_settings.parameters : p.type == "String"])
    error_message = "A8: String parameters with the descriptions of the template"
  }
}

run "outputs_equal_the_template" {
  command = apply

  assert {
    condition     = output.api_base_url == "https://api.example.com" && output.api_regional_domain_name == "d-example.execute-api.us-east-2.amazonaws.com" && output.stage_name == "dev"
    error_message = "A12: ApiBaseUrl and ApiRegionalDomainName of the template"
  }
}

run "tracing_follows_the_input" {
  command = apply

  variables {
    enable_xray = false
  }

  assert {
    condition     = output.effective_settings.xray_tracing_enabled == false
    error_message = "A5: tracing off in the disposable profile when asked"
  }
}

run "strict_rejects_wildcard_origin" {
  command = plan

  variables {
    protection_profile = "strict"
    cors_allow_origin  = "*"
  }

  expect_failures = [var.cors_allow_origin]
}

run "strict_requires_tracing" {
  command = plan

  variables {
    protection_profile = "strict"
    enable_xray        = false
  }

  expect_failures = [var.enable_xray]
}

run "strict_requires_90_days_of_logs" {
  command = plan

  variables {
    protection_profile = "strict"
    log_retention_days = 30
  }

  expect_failures = [var.log_retention_days]
}

run "disposable_has_no_web_acl" {
  command = plan

  variables {
    web_acl_arn = "arn:aws:wafv2:us-east-2:000000000000:regional/webacl/baseline/00000000-0000-0000-0000-000000000000"
  }

  expect_failures = [var.web_acl_arn]
}

run "web_acl_association_in_strict" {
  command = apply

  variables {
    protection_profile = "strict"
    log_retention_days = 90
    web_acl_arn        = "arn:aws:wafv2:us-east-2:000000000000:regional/webacl/baseline/00000000-0000-0000-0000-000000000000"
  }

  assert {
    condition     = length(output.effective_settings.web_acl_associations) == 1
    error_message = "A9: the association is kept when a web ACL is given"
  }
}

run "release_requires_tracing" {
  command = plan

  variables {
    protection_profile = "release"
    enable_xray        = false
  }

  expect_failures = [var.enable_xray]
}

run "release_requires_90_days_of_logs" {
  command = plan

  variables {
    protection_profile = "release"
    log_retention_days = 30
  }

  expect_failures = [var.log_retention_days]
}

run "release_rejects_wildcard_origin" {
  command = plan

  variables {
    protection_profile = "release"
    cors_allow_origin  = "*"
  }

  expect_failures = [var.cors_allow_origin]
}

# The release profile does not apply the disposable rule: a web ACL is accepted and the 4XX alarm exists.
run "release_accepts_a_web_acl_and_keeps_the_4xx_alarm" {
  command = apply

  variables {
    protection_profile = "release"
    web_acl_arn        = "arn:aws:wafv2:us-east-2:000000000000:regional/webacl/baseline/00000000-0000-0000-0000-000000000000"
    client_error_alarm = { threshold = 300, period_seconds = 300, description = "API Gateway returned a high number of 4XX responses" }
  }

  assert {
    condition     = length(output.effective_settings.web_acl_associations) == 1 && join(",", sort(keys(output.effective_settings.alarms))) == "api_4xx,api_5xx"
    error_message = "A9, A10: association kept and 5XX plus 4XX alarms under the release profile"
  }
}

# domain_name is required in every profile.
run "domain_name_is_required_when_disposable" {
  command = plan

  variables {
    domain_name = ""
  }

  expect_failures = [var.domain_name]
}

run "domain_name_is_required_when_strict" {
  command = plan

  variables {
    protection_profile = "strict"
    domain_name        = ""
  }

  expect_failures = [var.domain_name]
}

run "unknown_profile_is_refused" {
  command = plan

  variables {
    protection_profile = "relaxed"
  }

  expect_failures = [var.protection_profile]
}
