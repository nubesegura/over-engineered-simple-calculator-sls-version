output "api_id" {
  description = "REST API id."
  value       = aws_api_gateway_rest_api.this.id
}

output "api_base_url" {
  description = "Base URL of the API through the custom domain (https://<domain>)."
  value       = "https://${var.domain_name}"
}

output "api_regional_domain_name" {
  description = "Regional domain name of the custom domain."
  value       = aws_api_gateway_domain_name.this.regional_domain_name
}

output "stage_name" {
  description = "Name of the stage."
  value       = aws_api_gateway_stage.this.stage_name
}

output "effective_settings" {
  description = "Settings that shape the API (read by the unit tests)."
  value = {
    api_name                     = aws_api_gateway_rest_api.this.name
    api_description              = aws_api_gateway_rest_api.this.description
    disable_execute_api_endpoint = aws_api_gateway_rest_api.this.disable_execute_api_endpoint
    body                         = jsondecode(aws_api_gateway_rest_api.this.body)
    stage_name                   = aws_api_gateway_stage.this.stage_name
    xray_tracing_enabled         = aws_api_gateway_stage.this.xray_tracing_enabled
    access_log_format            = one(aws_api_gateway_stage.this.access_log_settings).format
    access_log_group_name        = aws_cloudwatch_log_group.access.name
    execution_log_group_name     = aws_cloudwatch_log_group.execution.name
    log_retention_days           = aws_cloudwatch_log_group.access.retention_in_days
    method_settings              = one(aws_api_gateway_method_settings.all.settings)
    method_path                  = aws_api_gateway_method_settings.all.method_path
    domain_name                  = aws_api_gateway_domain_name.this.domain_name
    security_policy              = aws_api_gateway_domain_name.this.security_policy
    certificate_arn              = aws_api_gateway_domain_name.this.regional_certificate_arn
    mapping_base_path            = aws_api_gateway_base_path_mapping.root.base_path
    web_acl_associations         = [for a in aws_wafv2_web_acl_association.this : a.web_acl_arn]
    permissions                  = { for k, p in aws_lambda_permission.invoke : k => { function_name = p.function_name, qualifier = p.qualifier, source_arn = p.source_arn } }
    alarms                       = merge({ api_5xx = aws_cloudwatch_metric_alarm.api_5xx }, { for a in aws_cloudwatch_metric_alarm.api_4xx : "api_4xx" => a })
    parameters                   = { for k, p in aws_ssm_parameter.published : k => { description = p.description, type = p.type } }
  }
}
