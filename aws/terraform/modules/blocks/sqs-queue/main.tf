data "aws_partition" "current" {}

data "aws_region" "current" {}

data "aws_caller_identity" "current" {}

locals {
  queue_name = "sqs-${var.region_code}-${var.context}-${var.descriptor}-${var.env_type}"
  # Built from the name of the resource so that dependents wait for the queue and no cycle appears.
  queue_arn      = "arn:${data.aws_partition.current.partition}:sqs:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:${aws_sqs_queue.this.name}"
  events_service = "events.${data.aws_partition.current.dns_suffix}"
  alarm_name     = "alrm-${var.region_code}-${var.context}-${var.descriptor}-not-empty-${var.env_type}"

  # Allow statements first (one per rule, in the order given), then the TLS-only deny on the queue.
  allow_statements = [for r in var.allow_rules : {
    Sid       = r.sid
    Effect    = "Allow"
    Principal = { Service = local.events_service }
    Action    = "sqs:SendMessage"
    Resource  = local.queue_arn
    Condition = { ArnEquals = { "aws:SourceArn" = r.rule_arn } }
  }]

  deny_statements = [{
    Sid       = "DenyInsecureTransport"
    Effect    = "Deny"
    Principal = "*"
    Action    = "sqs:*"
    Resource  = local.queue_arn
    Condition = { Bool = { "aws:SecureTransport" = "false" } }
  }]

  queue_policy = {
    Version   = "2012-10-17"
    Statement = concat(local.allow_statements, local.deny_statements)
  }
}

# max_message_size is explicit: the provider default (262144) is lower than the AWS default (1048576) that
# CloudFormation queues keep.
resource "aws_sqs_queue" "this" {
  name                              = local.queue_name
  visibility_timeout_seconds        = var.visibility_timeout
  message_retention_seconds         = var.retention_seconds
  max_message_size                  = 1048576
  kms_master_key_id                 = var.kms_key_id
  kms_data_key_reuse_period_seconds = 300
  redrive_policy = var.redrive == null ? null : jsonencode({
    deadLetterTargetArn = var.redrive.dlq_arn
    maxReceiveCount     = var.redrive.max_receive_count
  })
}

resource "aws_sqs_queue_policy" "this" {
  queue_url = aws_sqs_queue.this.url
  policy    = jsonencode(local.queue_policy)
}

resource "aws_cloudwatch_metric_alarm" "not_empty" {
  count = var.alarm == null ? 0 : 1

  alarm_name          = local.alarm_name
  alarm_description   = var.alarm.description
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "ApproximateNumberOfMessagesVisible"
  namespace           = "AWS/SQS"
  period              = 300
  statistic           = "Maximum"
  threshold           = 0
  treat_missing_data  = "notBreaching"
  dimensions          = { QueueName = aws_sqs_queue.this.name }
  alarm_actions       = [var.alarm.topic_arn]
}
