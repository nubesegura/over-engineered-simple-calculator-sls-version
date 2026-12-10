output "queue_arn" {
  value = aws_sqs_queue.main.arn
}

output "queue_id" {
  value = aws_sqs_queue.main.id
}

output "queue_name" {
  value = aws_sqs_queue.main.name
}

output "dlq_arn" {
  value = aws_sqs_queue.dlq.arn
}

output "subscription_rule_arn" {
  value = var.eventbridge_subscription != null ? aws_cloudwatch_event_rule.subscription[0].arn : null
}

output "kms_key_arn" {
  value       = var.kms_key_arn
  description = "KMS key used by the queues (consumers need kms:Decrypt on it)"
}
