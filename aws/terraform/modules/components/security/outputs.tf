output "kms_key_arn" {
  description = "Main key ARN."
  value       = module.kms_key.key_arn
}

output "kms_key_id" {
  description = "Main key id."
  value       = module.kms_key.key_id
}

output "kms_alias_name" {
  description = "Main key alias."
  value       = module.kms_key.alias_name
}
