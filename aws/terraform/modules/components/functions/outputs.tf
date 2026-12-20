output "layer_version_arn" {
  description = "Dependencies layer version ARN."
  value       = module.layer.layer_version_arn
}

output "functions" {
  description = "Per function: name, alias ARNs, role and log group."
  value       = { for k, f in module.function : k => { function_name = f.function_name, alias_arn = f.alias_arn, alias_invoke_arn = f.alias_invoke_arn, role_arn = f.role_arn, log_group_arn = f.log_group_arn } }
}

output "config_digest" {
  description = "Digest of the settings that shape the functions (value of CONFIG_DIGEST)."
  value       = local.config_digest
}

output "effective_settings" {
  description = "Settings of the layer and of every function (read by the unit tests)."
  value = {
    layer     = module.layer.effective_settings
    functions = { for k, f in module.function : k => f.effective_settings }
  }
}
