output "event_bus_name" {
  value       = aws_cloudwatch_event_bus.main.name
  description = "Name of the custom EventBridge Bus"
}

output "event_bus_arn" {
  value       = aws_cloudwatch_event_bus.main.arn
  description = "ARN of the custom EventBridge Bus"
}

output "error_topic_arn" {
  value       = aws_sns_topic.internal_errors.arn
  description = "ARN of the SNS topic for internal errors"
}
