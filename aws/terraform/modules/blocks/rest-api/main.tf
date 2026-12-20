data "aws_partition" "current" {}

data "aws_region" "current" {}

data "aws_caller_identity" "current" {}

# The regional certificate is published by the shared resources; its ARN is read, never created here.
data "aws_ssm_parameter" "certificate" {
  name = var.certificate_ssm_name

  lifecycle {
    postcondition {
      condition     = startswith(self.insecure_value, "arn:${data.aws_partition.current.partition}:acm:${data.aws_region.current.region}:")
      error_message = "The SSM parameter ${var.certificate_ssm_name} must hold a regional certificate ARN of this Region (owner action: shared resources)."
    }
  }
}

locals {
  api_name    = "apig-${var.region_code}-${var.context}-${var.env_type}"
  stage_name  = var.env_type
  user_pool   = "arn:${data.aws_partition.current.partition}:cognito-idp:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:userpool/${var.cognito_user_pool_id}"
  access_logs = "/aws/apigateway/${local.api_name}/access"

  # One entry per route and base path (5 routes x 3 base paths = 15), keyed by route and base path slug.
  routes = merge([
    for prefix in var.base_paths : {
      for key, route in var.routes : "${key}-${prefix == "" ? "root" : replace(trimprefix(prefix, "/"), "/", "-")}" => merge(route, {
        full_path = "${prefix}/${route.path}"
        method    = lower(route.method)
      })
    }
  ]...)

  cors_headers = {
    "Access-Control-Allow-Origin"  = { schema = { type = "string" } }
    "Access-Control-Allow-Methods" = { schema = { type = "string" } }
    "Access-Control-Allow-Headers" = { schema = { type = "string" } }
  }

  # CORS preflight answered by the API itself (mock integration), without the authorizer: browsers never send the
  # Authorization header on a preflight.
  cors_options = {
    responses = { "200" = { description = "CORS preflight", headers = local.cors_headers } }
    "x-amazon-apigateway-integration" = {
      type             = "mock"
      requestTemplates = { "application/json" = "{\"statusCode\": 200}" }
      responses = {
        default = {
          statusCode = "200"
          responseParameters = {
            "method.response.header.Access-Control-Allow-Origin"  = "'${var.cors_allow_origin}'"
            "method.response.header.Access-Control-Allow-Methods" = "'GET,POST,OPTIONS'"
            "method.response.header.Access-Control-Allow-Headers" = "'Content-Type,Authorization'"
          }
        }
      }
    }
  }

  body_validation = {
    requestBody = {
      required = true
      content  = { "application/json" = { schema = { "$ref" = "#/components/schemas/${var.model.name}" } } }
    }
    "x-amazon-apigateway-request-validator" = var.validator_name
  }

  operations = {
    for key, route in local.routes : key => merge(
      {
        operationId = key
        responses   = { "200" = { description = "OK" } }
        security    = [{ (var.authorizer_name) = [] }]
        "x-amazon-apigateway-integration" = {
          type                = "aws_proxy"
          httpMethod          = "POST" # a function is always invoked with POST
          uri                 = route.invoke_arn
          passthroughBehavior = "when_no_match"
        }
      },
      # jsonencode/jsondecode: both branches of the conditional must have the same type.
      jsondecode(route.validate_body ? jsonencode(local.body_validation) : "{}")
    )
  }

  gateway_error_template = "{\"error\":{\"code\":\"$context.error.responseType\",\"message\":$context.error.messageString,\"request_id\":\"$context.requestId\"}}"
  gateway_cors_header    = { "gatewayresponse.header.Access-Control-Allow-Origin" = "'${var.cors_allow_origin}'" }

  openapi = {
    openapi = "3.0.1"
    info    = { title = local.api_name, version = "1.0" }

    paths = {
      for path in distinct([for route in local.routes : route.full_path]) : path => merge(
        { options = local.cors_options },
        { for key, route in local.routes : route.method => local.operations[key] if route.full_path == path }
      )
    }

    components = {
      securitySchemes = {
        (var.authorizer_name) = {
          type                           = "apiKey"
          name                           = "Authorization"
          in                             = "header"
          "x-amazon-apigateway-authtype" = "cognito_user_pools"
          "x-amazon-apigateway-authorizer" = {
            type         = "cognito_user_pools"
            providerARNs = [local.user_pool]
          }
        }
      }
      # Shape validation at the edge; types and business rules belong to the inbound adapter.
      schemas = { (var.model.name) = jsondecode(var.model.schema) }
    }

    "x-amazon-apigateway-request-validators" = {
      (var.validator_name) = { validateRequestBody = true, validateRequestParameters = false }
    }

    "x-amazon-apigateway-gateway-responses" = {
      BAD_REQUEST_BODY = {
        statusCode         = 400
        responseParameters = local.gateway_cors_header
        responseTemplates  = { "application/json" = "{\"error\":{\"code\":\"VALIDATION_ERROR\",\"message\":$context.error.validationErrorString,\"request_id\":\"$context.requestId\"}}" }
      }
      DEFAULT_4XX = {
        responseParameters = local.gateway_cors_header
        responseTemplates  = { "application/json" = local.gateway_error_template }
      }
      DEFAULT_5XX = {
        responseParameters = local.gateway_cors_header
        responseTemplates  = { "application/json" = local.gateway_error_template }
      }
    }
  }

  # The twelve fields of the template, in its order (an encoder would sort the keys).
  access_log_format = "{\"requestId\":\"$context.requestId\",\"ip\":\"$context.identity.sourceIp\",\"requestTime\":\"$context.requestTime\",\"httpMethod\":\"$context.httpMethod\",\"resourcePath\":\"$context.resourcePath\",\"status\":\"$context.status\",\"responseLength\":\"$context.responseLength\",\"integrationStatus\":\"$context.integrationStatus\",\"integrationLatency\":\"$context.integrationLatency\",\"errorMessage\":\"$context.error.message\",\"sub\":\"$context.authorizer.claims.sub\",\"wafResponseCode\":\"$context.wafResponseCode\"}"

  published_values = {
    dns_name       = aws_api_gateway_domain_name.this.regional_domain_name
    hosted_zone_id = aws_api_gateway_domain_name.this.regional_zone_id
  }
}

# No description, and the default endpoint is always disabled: clients can only use the custom domain.
resource "aws_api_gateway_rest_api" "this" {
  name                         = local.api_name
  body                         = jsonencode(local.openapi)
  disable_execute_api_endpoint = true

  endpoint_configuration {
    types = ["REGIONAL"]
  }
}

# A new deployment every time the definition changes; the old one is removed after the new one is in use.
resource "aws_api_gateway_deployment" "this" {
  rest_api_id = aws_api_gateway_rest_api.this.id

  triggers = {
    redeployment = sha1(aws_api_gateway_rest_api.this.body)
  }

  lifecycle {
    create_before_destroy = true
  }
}

# No customer managed key on log groups: the service-managed key is enough for these logs (control CW-07).
resource "aws_cloudwatch_log_group" "access" {
  name              = local.access_logs
  retention_in_days = var.log_retention_days
}

# The name is fixed by API Gateway: API-Gateway-Execution-Logs_<api id>/<stage>. It is created before the stage so
# that it carries the retention instead of the service creating it without one.
resource "aws_cloudwatch_log_group" "execution" {
  name              = "API-Gateway-Execution-Logs_${aws_api_gateway_rest_api.this.id}/${local.stage_name}"
  retention_in_days = var.log_retention_days
}

resource "aws_api_gateway_stage" "this" {
  rest_api_id          = aws_api_gateway_rest_api.this.id
  deployment_id        = aws_api_gateway_deployment.this.id
  stage_name           = local.stage_name
  xray_tracing_enabled = var.tracing

  access_log_settings {
    destination_arn = aws_cloudwatch_log_group.access.arn
    format          = local.access_log_format
  }

  depends_on = [aws_cloudwatch_log_group.execution]
}

resource "aws_api_gateway_method_settings" "all" {
  rest_api_id = aws_api_gateway_rest_api.this.id
  stage_name  = aws_api_gateway_stage.this.stage_name
  method_path = "*/*"

  settings {
    metrics_enabled        = true
    logging_level          = "ERROR"
    data_trace_enabled     = false
    throttling_rate_limit  = var.throttling.rate_limit
    throttling_burst_limit = var.throttling.burst_limit
  }
}

resource "aws_api_gateway_domain_name" "this" {
  domain_name              = var.domain_name
  regional_certificate_arn = data.aws_ssm_parameter.certificate.insecure_value
  security_policy          = "TLS_1_2"

  endpoint_configuration {
    types = ["REGIONAL"]
  }
}

# The domain root maps to the stage.
resource "aws_api_gateway_base_path_mapping" "root" {
  domain_name = aws_api_gateway_domain_name.this.domain_name
  api_id      = aws_api_gateway_rest_api.this.id
  stage_name  = aws_api_gateway_stage.this.stage_name
}

# Only the association is kept: the web ACL itself belongs to the account baseline.
resource "aws_wafv2_web_acl_association" "this" {
  count = var.web_acl_arn == "" ? 0 : 1

  resource_arn = aws_api_gateway_stage.this.arn
  web_acl_arn  = var.web_acl_arn
}

# The API may invoke the `live` alias of each function, scoped to one method and path.
resource "aws_lambda_permission" "invoke" {
  for_each = local.routes

  statement_id  = "AllowApiInvoke-${each.key}"
  action        = "lambda:InvokeFunction"
  function_name = each.value.function_name
  qualifier     = "live"
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_api_gateway_rest_api.this.execution_arn}/*/${upper(each.value.method)}${each.value.full_path}"
}

resource "aws_cloudwatch_metric_alarm" "api_5xx" {
  alarm_name          = "alrm-${var.region_code}-${var.context}-api-5xx-${var.env_type}"
  alarm_description   = "API Gateway returned 5XX responses"
  namespace           = "AWS/ApiGateway"
  metric_name         = "5XXError"
  statistic           = "Sum"
  period              = 60
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [var.alarm_topic_arn]

  dimensions = {
    ApiName = aws_api_gateway_rest_api.this.name
    Stage   = aws_api_gateway_stage.this.stage_name
  }
}

# Stands in for the web ACL when none is attached: floods of rejected, throttled or invalid calls.
resource "aws_cloudwatch_metric_alarm" "api_4xx" {
  count = var.client_error_alarm == null ? 0 : 1

  alarm_name          = "alrm-${var.region_code}-${var.context}-api-4xx-${var.env_type}"
  alarm_description   = var.client_error_alarm.description
  namespace           = "AWS/ApiGateway"
  metric_name         = "4XXError"
  statistic           = "Sum"
  period              = var.client_error_alarm.period_seconds
  evaluation_periods  = 1
  threshold           = var.client_error_alarm.threshold
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [var.alarm_topic_arn]

  dimensions = {
    ApiName = aws_api_gateway_rest_api.this.name
    Stage   = aws_api_gateway_stage.this.stage_name
  }
}

# Contract with the shared resources: target of the custom domain for their weighted records.
resource "aws_ssm_parameter" "published" {
  for_each = var.published_parameters

  name        = each.key
  description = each.value.description
  type        = "String"
  value       = local.published_values[each.value.attribute]
}
