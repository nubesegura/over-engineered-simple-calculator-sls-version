output "api_id" {
  description = "REST API id."
  value       = module.rest_api.api_id
}

output "api_base_url" {
  description = "Base URL of the API through the custom domain."
  value       = module.rest_api.api_base_url
}

output "api_regional_domain_name" {
  description = "Regional domain name of the custom domain."
  value       = module.rest_api.api_regional_domain_name
}

output "stage_name" {
  description = "Name of the stage."
  value       = module.rest_api.stage_name
}

output "effective_settings" {
  description = "Settings of the API (read by the unit tests)."
  value       = module.rest_api.effective_settings
}
