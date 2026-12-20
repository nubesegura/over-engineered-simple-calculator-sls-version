output "table_name" {
  description = "Table name."
  value       = module.table.table_name
}

output "table_arn" {
  description = "Table ARN."
  value       = module.table.table_arn
}

output "index_arns" {
  description = "Index ARNs by index name."
  value       = module.table.index_arns
}
