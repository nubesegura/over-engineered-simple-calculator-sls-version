data "aws_region" "current" {}
data "aws_caller_identity" "current" {}

locals {
  # Team naming convention: <acronym>-<region>-<context>[-<descriptor>]-<env-type>
  name_mid   = "${replace(data.aws_region.current.region, "-", "")}-${var.context}"
  account_id = data.aws_caller_identity.current.account_id
}

# ---------------------------------------------------------
# EventBridge bus, resource policy and archive
# ---------------------------------------------------------
resource "aws_cloudwatch_event_bus" "main" {
  name = "evb-${local.name_mid}-${var.env_type}"
}

# Only this environment's account may put events on the bus (EVB-03). Every environment
# lives in its own account, so events can never cross between environments.
resource "aws_cloudwatch_event_bus_policy" "main" {
  event_bus_name = aws_cloudwatch_event_bus.main.name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "OnlyThisAccountPutsEvents"
      Effect    = "Allow"
      Principal = { AWS = "arn:aws:iam::${local.account_id}:root" }
      Action    = "events:PutEvents"
      Resource  = aws_cloudwatch_event_bus.main.arn
    }]
  })
}

resource "aws_cloudwatch_event_archive" "main" {
  name             = "evba-${local.name_mid}-${var.env_type}"
  event_source_arn = aws_cloudwatch_event_bus.main.arn
  retention_days   = var.archive_retention_days
}

# ---------------------------------------------------------
# SNS topic for internal errors and alarms
# ---------------------------------------------------------
resource "aws_sns_topic" "internal_errors" {
  name              = "sns-${local.name_mid}-internal-errors-${var.env_type}"
  kms_master_key_id = var.kms_key_arn
}

resource "aws_sns_topic_policy" "internal_errors" {
  arn = aws_sns_topic.internal_errors.arn
  policy = jsonencode({
    Version = "2012-10-17"
    Id      = "InternalErrorsTopicPolicy"
    Statement = [
      {
        # Only the internal-errors rule of this bus (no confused deputy).
        Sid       = "AllowEventBridgeRule"
        Effect    = "Allow"
        Principal = { Service = "events.amazonaws.com" }
        Action    = "sns:Publish"
        Resource  = aws_sns_topic.internal_errors.arn
        Condition = { ArnEquals = { "aws:SourceArn" = aws_cloudwatch_event_rule.internal_errors.arn } }
      },
      {
        # Only the CloudWatch alarms of this account.
        Sid       = "AllowCloudWatchAlarms"
        Effect    = "Allow"
        Principal = { Service = "cloudwatch.amazonaws.com" }
        Action    = "sns:Publish"
        Resource  = aws_sns_topic.internal_errors.arn
        Condition = {
          StringEquals = { "aws:SourceAccount" = local.account_id }
          ArnLike      = { "aws:SourceArn" = "arn:aws:cloudwatch:${data.aws_region.current.region}:${local.account_id}:alarm:*" }
        }
      },
      {
        # Encryption in transit (SNS-03).
        Sid       = "DenyInsecureTransport"
        Effect    = "Deny"
        Principal = "*"
        Action    = ["sns:Publish", "sns:Subscribe"]
        Resource  = aws_sns_topic.internal_errors.arn
        Condition = { Bool = { "aws:SecureTransport" = "false" } }
      },
    ]
  })
}

resource "aws_sns_topic_subscription" "internal_errors_email" {
  topic_arn = aws_sns_topic.internal_errors.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

# ---------------------------------------------------------
# EventBridge rule -> SNS, with retries and a DLQ so no alert is lost silently
# ---------------------------------------------------------
resource "aws_cloudwatch_event_rule" "internal_errors" {
  name           = "evr-${local.name_mid}-internal-errors-${var.env_type}"
  description    = "Capture internal errors and route to SNS"
  event_bus_name = aws_cloudwatch_event_bus.main.name

  event_pattern = jsonencode({
    source      = ["calculator.errors"]
    detail-type = ["InternalErrorOccurred"]
  })
}

resource "aws_cloudwatch_event_target" "sns_errors" {
  rule           = aws_cloudwatch_event_rule.internal_errors.name
  event_bus_name = aws_cloudwatch_event_bus.main.name
  target_id      = "SendToSNS"
  arn            = aws_sns_topic.internal_errors.arn

  retry_policy {
    maximum_event_age_in_seconds = 86400
    maximum_retry_attempts       = 185
  }

  dead_letter_config {
    arn = aws_sqs_queue.alerts_dlq.arn
  }

  input_transformer {
    input_paths = {
      service        = "$.detail.service"
      environment    = "$.detail.environment"
      error_type     = "$.detail.error_type"
      error_message  = "$.detail.error_message"
      correlation_id = "$.detail.correlation_id"
    }
    input_template = <<EOF
"INTERNAL ERROR REPORT"
"---------------------"
"Service: <service>"
"Environment: <environment>"
"Correlation ID: <correlation_id>"
"Error Type: <error_type>"

"Error Message:"
"<error_message>"
EOF
  }
}

resource "aws_sqs_queue" "alerts_dlq" {
  name                              = "sqs-${local.name_mid}-alerts-dlq-${var.env_type}"
  message_retention_seconds         = 1209600 # 14 days
  kms_master_key_id                 = var.kms_key_arn
  kms_data_key_reuse_period_seconds = 300
}

resource "aws_sqs_queue_policy" "alerts_dlq" {
  queue_url = aws_sqs_queue.alerts_dlq.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "AllowInternalErrorsRuleDeadLetters"
        Effect    = "Allow"
        Principal = { Service = "events.amazonaws.com" }
        Action    = "sqs:SendMessage"
        Resource  = aws_sqs_queue.alerts_dlq.arn
        Condition = { ArnEquals = { "aws:SourceArn" = aws_cloudwatch_event_rule.internal_errors.arn } }
      },
      {
        Sid       = "DenyInsecureTransport"
        Effect    = "Deny"
        Principal = "*"
        Action    = "sqs:*"
        Resource  = aws_sqs_queue.alerts_dlq.arn
        Condition = { Bool = { "aws:SecureTransport" = "false" } }
      },
    ]
  })
}

# If the alert path itself is broken this alarm may not reach the email either, but it
# leaves the failure visible in the console and in the alarm history.
resource "aws_cloudwatch_metric_alarm" "alerts_dlq_not_empty" {
  alarm_name          = "alrm-${local.name_mid}-alerts-dlq-not-empty-${var.env_type}"
  alarm_description   = "Internal error alerts could not be delivered to ${aws_sns_topic.internal_errors.name}"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "ApproximateNumberOfMessagesVisible"
  namespace           = "AWS/SQS"
  period              = 300
  statistic           = "Maximum"
  threshold           = 0
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.internal_errors.arn]

  dimensions = {
    QueueName = aws_sqs_queue.alerts_dlq.name
  }
}
