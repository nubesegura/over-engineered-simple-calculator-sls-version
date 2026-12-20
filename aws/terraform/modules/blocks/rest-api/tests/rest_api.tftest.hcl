# Rows A1-A10 and A12 of the design: the API, its definition, stage, logs, domain, permissions, alarms and published
# parameters equal the CloudFormation resources (names, routes, descriptions, formats).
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
  context              = "demo"
  region_code          = "useast2"
  env_type             = "dev"
  base_paths           = ["/api/sls/v1", "/api/v1", ""]
  authorizer_name      = "CognitoAuth"
  cognito_user_pool_id = "us-east-2_Example1"
  validator_name       = "body-only"
  cors_allow_origin    = "https://app.example.com"
  throttling           = { rate_limit = 20, burst_limit = 40 }
  tracing              = true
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

run "api_name_and_no_description" {
  command = plan

  # The provider marks the description as computed, so only its sources are checked: the definition carries none.
  assert {
    condition     = jsondecode(aws_api_gateway_rest_api.this.body).info == { title = "apig-useast2-demo-dev", version = "1.0" } && aws_api_gateway_rest_api.this.name == "apig-useast2-demo-dev"
    error_message = "A1: name by formula and no description in the definition"
  }
}

run "api_and_definition" {
  command = apply

  assert {
    condition     = aws_api_gateway_rest_api.this.disable_execute_api_endpoint == true && join(",", one(aws_api_gateway_rest_api.this.endpoint_configuration).types) == "REGIONAL"
    error_message = "A1: regional API with the execute-api endpoint always disabled"
  }
  assert {
    condition     = length(output.effective_settings.body.paths) == 15 && output.effective_settings.body.openapi == "3.0.1"
    error_message = "A2: OpenAPI 3.0 body with 15 paths (5 routes under 3 base paths)"
  }
  assert {
    condition     = length([for p, ops in output.effective_settings.body.paths : p if contains(keys(ops), "options")]) == 15
    error_message = "A4: one OPTIONS per path"
  }
  assert {
    condition     = length(flatten([for p, ops in output.effective_settings.body.paths : [for m in keys(ops) : m if m != "options"]])) == 15
    error_message = "A2: 15 method routes"
  }
  assert {
    condition     = alltrue([for p in ["/add", "/sub", "/mul", "/div", "/api/v1/add", "/api/v1/sub", "/api/v1/mul", "/api/v1/div", "/api/sls/v1/add", "/api/sls/v1/sub", "/api/sls/v1/mul", "/api/sls/v1/div"] : contains(keys(output.effective_settings.body.paths[p]), "post")]) && alltrue([for p in ["/history", "/api/v1/history", "/api/sls/v1/history"] : contains(keys(output.effective_settings.body.paths[p]), "get")])
    error_message = "A2: POST add, sub, mul, div and GET history under the root, /api/v1 and /api/sls/v1"
  }
}

run "authorizer_validator_model" {
  command = apply

  assert {
    condition     = contains(keys(output.effective_settings.body.components.securitySchemes), "CognitoAuth") && output.effective_settings.body.components.securitySchemes.CognitoAuth["x-amazon-apigateway-authtype"] == "cognito_user_pools"
    error_message = "A3: authorizer CognitoAuth on the user pool"
  }
  assert {
    condition     = output.effective_settings.body.components.securitySchemes.CognitoAuth["x-amazon-apigateway-authorizer"].providerARNs == ["arn:aws:cognito-idp:us-east-2:000000000000:userpool/us-east-2_Example1"]
    error_message = "A3: the authorizer reads the user pool of this account and Region"
  }
  assert {
    condition     = contains(keys(output.effective_settings.body["x-amazon-apigateway-request-validators"]), "body-only") && output.effective_settings.body["x-amazon-apigateway-request-validators"]["body-only"].validateRequestBody == true
    error_message = "A3: validator body-only validates the body only"
  }
  assert {
    condition     = contains(keys(output.effective_settings.body.components.schemas), "calculationrequest") && output.effective_settings.body.components.schemas.calculationrequest.required == ["a", "b"]
    error_message = "A3: model calculationrequest requires a and b"
  }
  assert {
    condition     = output.effective_settings.body.paths["/add"].post["x-amazon-apigateway-request-validator"] == "body-only" && output.effective_settings.body.paths["/api/v1/div"].post.requestBody.required == true
    error_message = "A3: arithmetic routes validate the body"
  }
  assert {
    condition     = !contains(keys(output.effective_settings.body.paths["/history"].get), "x-amazon-apigateway-request-validator") && output.effective_settings.body.paths["/history"].get.security == [{ CognitoAuth = [] }]
    error_message = "A3: history has no body validation and requires the authorizer"
  }
  assert {
    condition     = output.effective_settings.body.paths["/add"].post["x-amazon-apigateway-integration"].uri == var.routes.add.invoke_arn && output.effective_settings.body.paths["/add"].post["x-amazon-apigateway-integration"].type == "aws_proxy"
    error_message = "A2: proxy integration on the live alias"
  }
}

run "cors_and_gateway_responses" {
  command = apply

  assert {
    condition     = !contains(keys(output.effective_settings.body.paths["/add"].options), "security") && output.effective_settings.body.paths["/add"].options["x-amazon-apigateway-integration"].type == "mock"
    error_message = "A4: the preflight is a mock without authorizer"
  }
  assert {
    condition     = output.effective_settings.body.paths["/add"].options["x-amazon-apigateway-integration"].responses.default.responseParameters["method.response.header.Access-Control-Allow-Origin"] == "'https://app.example.com'" && output.effective_settings.body.paths["/add"].options["x-amazon-apigateway-integration"].responses.default.responseParameters["method.response.header.Access-Control-Allow-Methods"] == "'GET,POST,OPTIONS'" && output.effective_settings.body.paths["/add"].options["x-amazon-apigateway-integration"].responses.default.responseParameters["method.response.header.Access-Control-Allow-Headers"] == "'Content-Type,Authorization'"
    error_message = "A4: origin of the input, methods GET,POST,OPTIONS and headers Content-Type,Authorization"
  }
  assert {
    condition     = join(",", sort(keys(output.effective_settings.body["x-amazon-apigateway-gateway-responses"]))) == "BAD_REQUEST_BODY,DEFAULT_4XX,DEFAULT_5XX"
    error_message = "A4: three gateway responses"
  }
  assert {
    condition     = output.effective_settings.body["x-amazon-apigateway-gateway-responses"].BAD_REQUEST_BODY.statusCode == 400 && output.effective_settings.body["x-amazon-apigateway-gateway-responses"].BAD_REQUEST_BODY.responseParameters["gatewayresponse.header.Access-Control-Allow-Origin"] == "'https://app.example.com'"
    error_message = "A4: BAD_REQUEST_BODY answers 400 with the origin header"
  }
  assert {
    condition     = output.effective_settings.body["x-amazon-apigateway-gateway-responses"].DEFAULT_4XX.responseTemplates["application/json"] == "{\"error\":{\"code\":\"$context.error.responseType\",\"message\":$context.error.messageString,\"request_id\":\"$context.requestId\"}}" && output.effective_settings.body["x-amazon-apigateway-gateway-responses"].BAD_REQUEST_BODY.responseTemplates["application/json"] == "{\"error\":{\"code\":\"VALIDATION_ERROR\",\"message\":$context.error.validationErrorString,\"request_id\":\"$context.requestId\"}}"
    error_message = "A4: error shape of the template"
  }
}

run "stage_logs_and_method_settings" {
  command = apply

  assert {
    condition     = aws_api_gateway_stage.this.stage_name == "dev" && aws_api_gateway_stage.this.xray_tracing_enabled == true
    error_message = "A5: stage named after the environment, tracing from the input"
  }
  assert {
    condition     = output.effective_settings.access_log_format == "{\"requestId\":\"$context.requestId\",\"ip\":\"$context.identity.sourceIp\",\"requestTime\":\"$context.requestTime\",\"httpMethod\":\"$context.httpMethod\",\"resourcePath\":\"$context.resourcePath\",\"status\":\"$context.status\",\"responseLength\":\"$context.responseLength\",\"integrationStatus\":\"$context.integrationStatus\",\"integrationLatency\":\"$context.integrationLatency\",\"errorMessage\":\"$context.error.message\",\"sub\":\"$context.authorizer.claims.sub\",\"wafResponseCode\":\"$context.wafResponseCode\"}"
    error_message = "A5: the 12-field access log format of the template, in its order"
  }
  assert {
    condition     = length(jsondecode(output.effective_settings.access_log_format)) == 12
    error_message = "A5: twelve fields"
  }
  assert {
    condition     = output.effective_settings.method_path == "*/*" && output.effective_settings.method_settings.logging_level == "ERROR" && output.effective_settings.method_settings.data_trace_enabled == false && output.effective_settings.method_settings.metrics_enabled == true
    error_message = "A5: all methods, ERROR execution logs, no data trace, metrics on"
  }
  assert {
    condition     = output.effective_settings.method_settings.throttling_rate_limit == 20 && output.effective_settings.method_settings.throttling_burst_limit == 40
    error_message = "A5: throttling from the inputs"
  }
  assert {
    condition     = aws_cloudwatch_log_group.access.name == "/aws/apigateway/apig-useast2-demo-dev/access" && aws_cloudwatch_log_group.access.retention_in_days == 90 && aws_cloudwatch_log_group.access.kms_key_id == null
    error_message = "A5: access log group, retention of the input, no customer managed key"
  }
  assert {
    condition     = aws_cloudwatch_log_group.execution.name == "API-Gateway-Execution-Logs_a1b2c3d4e5/dev" && aws_cloudwatch_log_group.execution.retention_in_days == 90 && aws_cloudwatch_log_group.execution.kms_key_id == null
    error_message = "A6: execution log group named by API Gateway, with retention"
  }
}

run "deployment_replaced_on_change" {
  command = apply

  assert {
    condition     = aws_api_gateway_deployment.this.triggers.redeployment == sha1(aws_api_gateway_rest_api.this.body)
    error_message = "A5: the deployment is replaced when the definition changes"
  }
}

run "custom_domain_and_mapping" {
  command = apply

  assert {
    condition     = aws_api_gateway_domain_name.this.domain_name == "api.example.com" && aws_api_gateway_domain_name.this.security_policy == "TLS_1_2" && join(",", one(aws_api_gateway_domain_name.this.endpoint_configuration).types) == "REGIONAL"
    error_message = "A7: regional domain with TLS 1.2"
  }
  assert {
    condition     = aws_api_gateway_domain_name.this.regional_certificate_arn == "arn:aws:acm:us-east-2:000000000000:certificate/00000000-0000-0000-0000-000000000000" && data.aws_ssm_parameter.certificate.name == "/demo/dev/api-certificate-arn"
    error_message = "A7: certificate ARN read from SSM"
  }
  assert {
    condition     = aws_api_gateway_base_path_mapping.root.stage_name == "dev" && aws_api_gateway_base_path_mapping.root.domain_name == "api.example.com" && aws_api_gateway_base_path_mapping.root.base_path == null
    error_message = "A7: root mapping to the stage"
  }
}

run "web_acl_association_optional" {
  command = apply

  assert {
    condition     = length(aws_wafv2_web_acl_association.this) == 0
    error_message = "A9: no association without a web ACL ARN"
  }
}

run "web_acl_association_when_given" {
  command = apply

  variables {
    web_acl_arn = "arn:aws:wafv2:us-east-2:000000000000:regional/webacl/baseline/00000000-0000-0000-0000-000000000000"
  }

  assert {
    condition     = length(aws_wafv2_web_acl_association.this) == 1 && aws_wafv2_web_acl_association.this[0].web_acl_arn == var.web_acl_arn && aws_wafv2_web_acl_association.this[0].resource_arn == "arn:aws:apigateway:us-east-2::/restapis/a1b2c3d4e5/stages/dev"
    error_message = "A9: the stage is associated with the given web ACL"
  }
}

run "invoke_permissions_on_live" {
  command = apply

  assert {
    condition     = length(aws_lambda_permission.invoke) == 15
    error_message = "A5: one invoke permission per method route"
  }
  assert {
    condition     = alltrue([for k, p in aws_lambda_permission.invoke : p.qualifier == "live" && p.principal == "apigateway.amazonaws.com" && p.action == "lambda:InvokeFunction"])
    error_message = "A5: every permission targets the live alias for the API Gateway service"
  }
  assert {
    condition     = aws_lambda_permission.invoke["add-root"].source_arn == "arn:aws:execute-api:us-east-2:000000000000:a1b2c3d4e5/*/POST/add" && aws_lambda_permission.invoke["history-api-sls-v1"].source_arn == "arn:aws:execute-api:us-east-2:000000000000:a1b2c3d4e5/*/GET/api/sls/v1/history" && aws_lambda_permission.invoke["div-api-v1"].function_name == "fnc-useast2-demo-calc-div-dev"
    error_message = "A5: permissions scoped to the method and path of each route"
  }
}

run "alarm_5xx_and_no_4xx_by_default" {
  command = apply

  assert {
    condition     = length(output.effective_settings.alarms) == 1 && aws_cloudwatch_metric_alarm.api_5xx.alarm_name == "alrm-useast2-demo-api-5xx-dev"
    error_message = "A10: a single 5XX alarm when no client error alarm is given"
  }
  assert {
    condition     = aws_cloudwatch_metric_alarm.api_5xx.alarm_description == "API Gateway returned 5XX responses" && aws_cloudwatch_metric_alarm.api_5xx.metric_name == "5XXError" && aws_cloudwatch_metric_alarm.api_5xx.namespace == "AWS/ApiGateway" && aws_cloudwatch_metric_alarm.api_5xx.statistic == "Sum" && aws_cloudwatch_metric_alarm.api_5xx.period == 60 && aws_cloudwatch_metric_alarm.api_5xx.threshold == 0 && aws_cloudwatch_metric_alarm.api_5xx.comparison_operator == "GreaterThanThreshold" && aws_cloudwatch_metric_alarm.api_5xx.treat_missing_data == "notBreaching" && aws_cloudwatch_metric_alarm.api_5xx.evaluation_periods == 1
    error_message = "A10: 5XX alarm settings of the template"
  }
  assert {
    condition     = aws_cloudwatch_metric_alarm.api_5xx.dimensions == tomap({ ApiName = "apig-useast2-demo-dev", Stage = "dev" }) && aws_cloudwatch_metric_alarm.api_5xx.alarm_actions == toset(["arn:aws:sns:us-east-2:000000000000:sns-useast2-demo-internal-errors-dev"])
    error_message = "A10: dimensions api name and stage, action on the topic"
  }
}

run "alarm_4xx_when_given" {
  command = apply

  variables {
    client_error_alarm = { threshold = 300, period_seconds = 300, description = "API Gateway returned a high number of 4XX responses" }
  }

  assert {
    condition     = length(output.effective_settings.alarms) == 2 && aws_cloudwatch_metric_alarm.api_4xx[0].alarm_name == "alrm-useast2-demo-api-4xx-dev"
    error_message = "A10: 5XX plus 4XX"
  }
  assert {
    condition     = aws_cloudwatch_metric_alarm.api_4xx[0].metric_name == "4XXError" && aws_cloudwatch_metric_alarm.api_4xx[0].period == 300 && aws_cloudwatch_metric_alarm.api_4xx[0].threshold == 300 && aws_cloudwatch_metric_alarm.api_4xx[0].statistic == "Sum" && aws_cloudwatch_metric_alarm.api_4xx[0].alarm_description == "API Gateway returned a high number of 4XX responses"
    error_message = "A10: 4XX alarm settings of the template"
  }
}

run "published_parameters" {
  command = apply

  assert {
    condition     = join(",", sort(keys(output.effective_settings.parameters))) == "/demo/dev/api-backends/sls/dns-name,/demo/dev/api-backends/sls/hosted-zone-id"
    error_message = "A8: the two contract parameter names"
  }
  assert {
    condition     = output.effective_settings.parameters["/demo/dev/api-backends/sls/dns-name"].description == "Regional domain name of the sls API custom domain" && output.effective_settings.parameters["/demo/dev/api-backends/sls/hosted-zone-id"].description == "Regional hosted zone id of the sls API custom domain"
    error_message = "A8: descriptions of the template"
  }
  assert {
    condition     = alltrue([for k, p in output.effective_settings.parameters : p.type == "String"]) && aws_ssm_parameter.published["/demo/dev/api-backends/sls/dns-name"].value == "d-example.execute-api.us-east-2.amazonaws.com" && aws_ssm_parameter.published["/demo/dev/api-backends/sls/hosted-zone-id"].value == "ZEXAMPLE0000"
    error_message = "A8: String parameters holding the regional domain name and its hosted zone id"
  }
}

run "outputs_equal_the_template" {
  command = apply

  assert {
    condition     = output.api_base_url == "https://api.example.com" && output.api_regional_domain_name == "d-example.execute-api.us-east-2.amazonaws.com" && output.api_id == "a1b2c3d4e5" && output.stage_name == "dev"
    error_message = "A12: ApiBaseUrl is https://<domain>; regional domain name of the custom domain"
  }
}

run "empty_domain_is_rejected" {
  command = plan

  variables {
    domain_name = ""
  }

  expect_failures = [var.domain_name]
}

run "unknown_attribute_is_rejected" {
  command = plan

  variables {
    published_parameters = { "/demo/dev/x" = { description = "x", attribute = "arn" } }
  }

  expect_failures = [var.published_parameters]
}

# A2: a base path with a trailing slash or capital letters is refused (only "", "/api/v1" style prefixes).
run "base_path_with_trailing_slash_is_rejected" {
  command = plan

  variables {
    base_paths = ["", "/api/v1/"]
  }

  expect_failures = [var.base_paths]
}

run "base_path_with_capitals_is_rejected" {
  command = plan

  variables {
    base_paths = ["/Api/v1"]
  }

  expect_failures = [var.base_paths]
}

# A3: a validator name with characters outside letters, digits and dashes is refused.
run "validator_name_with_underscore_is_rejected" {
  command = plan

  variables {
    validator_name = "body_only"
  }

  expect_failures = [var.validator_name]
}

run "empty_cors_origin_is_rejected" {
  command = plan

  variables {
    cors_allow_origin = ""
  }

  expect_failures = [var.cors_allow_origin]
}
