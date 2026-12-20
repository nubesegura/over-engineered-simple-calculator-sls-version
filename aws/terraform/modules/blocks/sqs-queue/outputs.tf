output "queue_name" {
  description = "Queue name."
  value       = aws_sqs_queue.this.name
}

output "queue_arn" {
  description = "Queue ARN."
  value       = local.queue_arn
}

output "queue_url" {
  description = "Queue URL."
  value       = aws_sqs_queue.this.url
}

output "effective_settings" {
  description = "Settings the queue was configured with (read by the unit tests of the components)."
  value = {
    visibility_timeout = aws_sqs_queue.this.visibility_timeout_seconds
    retention_seconds  = aws_sqs_queue.this.message_retention_seconds
    max_message_size   = aws_sqs_queue.this.max_message_size
    kms_key_id         = aws_sqs_queue.this.kms_master_key_id
    kms_reuse_seconds  = aws_sqs_queue.this.kms_data_key_reuse_period_seconds
    redrive_dlq_arn    = var.redrive == null ? null : var.redrive.dlq_arn
    redrive_max_count  = var.redrive == null ? null : var.redrive.max_receive_count
    policy_sids        = [for s in local.queue_policy.Statement : s.Sid]
    alarm_name         = var.alarm == null ? null : local.alarm_name
    alarm_description  = var.alarm == null ? null : var.alarm.description
  }
}
