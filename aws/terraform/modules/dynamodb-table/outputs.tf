output "table_name" {
  value       = aws_dynamodb_table.this.name
  description = "Name of the table"
}

output "table_arn" {
  value       = aws_dynamodb_table.this.arn
  description = "ARN of the table"
}

output "index_arns" {
  value       = { for gsi in var.global_secondary_indexes : gsi.name => "${aws_dynamodb_table.this.arn}/index/${gsi.name}" }
  description = "ARN of each global secondary index, by index name (for IAM policies)"
}
