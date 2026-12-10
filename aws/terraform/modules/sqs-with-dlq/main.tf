data "aws_region" "current" {}

locals {
  # Team naming convention: <acronym>-<region>-<context>[-<descriptor>]-<env-type>
  name_mid   = "${replace(data.aws_region.current.region, "-", "")}-${var.context}"
  queue_name = "sqs-${local.name_mid}-${var.descriptor}-${var.env_type}"
}

# ---------------------------------------------------------
# SQS Dead Letter Queue
# ---------------------------------------------------------
resource "aws_sqs_queue" "dlq" {
  name                              = "sqs-${local.name_mid}-${var.descriptor}-dlq-${var.env_type}"
  message_retention_seconds         = 1209600 # 14 days
  kms_master_key_id                 = var.kms_key_arn
  kms_data_key_reuse_period_seconds = 300
}

# ---------------------------------------------------------
# SQS Main Queue
# ---------------------------------------------------------
resource "aws_sqs_queue" "main" {
  name                              = local.queue_name
  visibility_timeout_seconds        = var.visibility_timeout_seconds
  message_retention_seconds         = 345600 # 4 days
  kms_master_key_id                 = var.kms_key_arn
  kms_data_key_reuse_period_seconds = 300

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dlq.arn
    maxReceiveCount     = var.max_receive_count
  })
}

resource "aws_sqs_queue_redrive_allow_policy" "main" {
  queue_url = aws_sqs_queue.dlq.id

  redrive_allow_policy = jsonencode({
    redrivePermission = "byQueue",
    sourceQueueArns   = [aws_sqs_queue.main.arn]
  })
}

# ---------------------------------------------------------
# DLQ Alarm
# ---------------------------------------------------------
resource "aws_cloudwatch_metric_alarm" "dlq_not_empty" {
  alarm_name          = "alrm-${local.name_mid}-${var.descriptor}-dlq-not-empty-${var.env_type}"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "ApproximateNumberOfMessagesVisible"
  namespace           = "AWS/SQS"
  period              = 300
  statistic           = "Maximum"
  threshold           = 0
  treat_missing_data  = "notBreaching"
  alarm_description   = "Messages found in DLQ ${aws_sqs_queue.dlq.name}"
  alarm_actions       = [var.alarm_topic_arn]

  dimensions = {
    QueueName = aws_sqs_queue.dlq.name
  }
}

# ---------------------------------------------------------
# EventBridge subscription (optional): bus rule -> queue.
# The consumer owns its subscription, so producers never change when one is added.
# ---------------------------------------------------------
resource "aws_cloudwatch_event_rule" "subscription" {
  count          = var.eventbridge_subscription != null ? 1 : 0
  name           = "evr-${local.name_mid}-${var.descriptor}-subscription-${var.env_type}"
  description    = "Routes matching events from ${var.eventbridge_subscription.event_bus_name} to ${local.queue_name}"
  event_bus_name = var.eventbridge_subscription.event_bus_name
  event_pattern  = jsonencode(var.eventbridge_subscription.event_pattern)
}

resource "aws_cloudwatch_event_target" "subscription" {
  count          = var.eventbridge_subscription != null ? 1 : 0
  rule           = aws_cloudwatch_event_rule.subscription[0].name
  event_bus_name = var.eventbridge_subscription.event_bus_name
  target_id      = "SendToSQS"
  arn            = aws_sqs_queue.main.arn

  retry_policy {
    maximum_event_age_in_seconds = 3600
    maximum_retry_attempts       = 10
  }

  # If EventBridge cannot deliver the event to the queue, it goes to the DLQ
  # (the same DLQ alarm covers both cases).
  dead_letter_config {
    arn = aws_sqs_queue.dlq.arn
  }
}

locals {
  subscription_rule_arns = [for rule in aws_cloudwatch_event_rule.subscription : rule.arn]

  # Encryption in transit (SQS-06): every request without TLS is denied.
  deny_insecure_transport = {
    Sid       = "DenyInsecureTransport"
    Effect    = "Deny"
    Principal = "*"
    Action    = "sqs:*"
    Resource  = "*"
    Condition = { Bool = { "aws:SecureTransport" = "false" } }
  }
}

resource "aws_sqs_queue_policy" "main" {
  queue_url = aws_sqs_queue.main.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat(
      [local.deny_insecure_transport],
      [for arn in local.subscription_rule_arns : {
        Sid       = "AllowEventBridgeRule"
        Effect    = "Allow"
        Principal = { Service = "events.amazonaws.com" }
        Action    = "sqs:SendMessage"
        Resource  = aws_sqs_queue.main.arn
        Condition = { ArnEquals = { "aws:SourceArn" = arn } }
      }],
    )
  })
}

resource "aws_sqs_queue_policy" "dlq" {
  queue_url = aws_sqs_queue.dlq.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat(
      [local.deny_insecure_transport],
      [for arn in local.subscription_rule_arns : {
        Sid       = "AllowEventBridgeDeadLetter"
        Effect    = "Allow"
        Principal = { Service = "events.amazonaws.com" }
        Action    = "sqs:SendMessage"
        Resource  = aws_sqs_queue.dlq.arn
        Condition = { ArnEquals = { "aws:SourceArn" = arn } }
      }],
    )
  })
}
