output "table_name" {
  description = "Table name."
  value       = aws_dynamodb_table.this.name
}

output "table_arn" {
  description = "Table ARN."
  value       = local.table_arn
}

output "index_arns" {
  description = "Index ARNs by index name."
  value       = { for g in var.global_secondary_indexes : g.name => "${local.table_arn}/index/${g.name}" }
}

output "effective_settings" {
  description = "Settings the table was configured with (read by the unit tests of the components)."
  value = {
    billing_mode        = aws_dynamodb_table.this.billing_mode
    pitr                = var.point_in_time_recovery
    deletion_protection = aws_dynamodb_table.this.deletion_protection_enabled
    contributor_tables  = length(aws_dynamodb_contributor_insights.table)
    contributor_indexes = length(aws_dynamodb_contributor_insights.index)
    alarm_names         = sort([for a in local.alarms : a.name])
  }
}
