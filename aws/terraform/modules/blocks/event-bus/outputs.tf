output "bus_name" {
  description = "Event bus name."
  value       = aws_cloudwatch_event_bus.this.name
}

output "bus_arn" {
  description = "Event bus ARN."
  value       = local.bus_arn
}

output "archive_name" {
  description = "Event archive name."
  value       = aws_cloudwatch_event_archive.this.name
}
