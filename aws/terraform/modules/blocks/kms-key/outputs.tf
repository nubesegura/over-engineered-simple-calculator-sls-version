output "alias_name" {
  description = "Alias of the key."
  value       = aws_kms_alias.this.name
}

output "key_id" {
  description = "Key id."
  value       = aws_kms_key.this.key_id
}

output "key_arn" {
  description = "Key ARN."
  value       = aws_kms_key.this.arn
}

output "effective_settings" {
  description = "Settings the key was configured with (read by the unit tests of the components)."
  value = {
    description          = aws_kms_key.this.description
    deletion_window_days = aws_kms_key.this.deletion_window_in_days
    rotation             = aws_kms_key.this.enable_key_rotation
    via_services         = local.via_services
    service_producers    = var.service_producers
  }
}
