output "api_id" {
  value       = aws_api_gateway_rest_api.this.id
  description = "ID of the REST API"
}

output "stage_invoke_url" {
  value       = aws_api_gateway_stage.this.invoke_url
  description = "Invoke URL of the stage (disabled when a custom domain is set)"
}

output "api_base_url" {
  value = (
    local.custom_domain_enabled
    ? "https://${try(var.custom_domain.domain_name, "")}${var.base_paths[0]}"
    : "${aws_api_gateway_stage.this.invoke_url}${var.base_paths[0]}"
  )
  description = "Base URL for consumers (API_BASE_URL) with the first prefix of base_paths: the custom domain when set, e.g. https://api.example.com/api/sls/v1"
}

output "web_acl_arn" {
  value       = try(aws_wafv2_web_acl.api[0].arn, null)
  description = "ARN of the WAF web ACL on the stage (null when WAF is off)"
}

output "api_base_urls" {
  value = [
    for prefix in var.base_paths :
    local.custom_domain_enabled ? "https://${try(var.custom_domain.domain_name, "")}${prefix}" : "${aws_api_gateway_stage.this.invoke_url}${prefix}"
  ]
  description = "Base URL of every served prefix (used by the smoke test)"
}
