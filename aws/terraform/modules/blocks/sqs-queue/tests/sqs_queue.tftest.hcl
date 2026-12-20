# Rows M6-M10: queues, redrive, policies and alarm equal the CloudFormation resources.
mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "000000000000" }
  }
  mock_data "aws_region" {
    defaults = { region = "us-east-2" }
  }
  mock_data "aws_partition" {
    defaults = { partition = "aws", dns_suffix = "amazonaws.com" }
  }
}

variables {
  context     = "demo"
  region_code = "useast2"
  env_type    = "dev"
  descriptor  = "history"
  kms_key_id  = "00000000-0000-0000-0000-000000000000"
}

run "history_queue" {
  command = plan

  variables {
    visibility_timeout = 60
    retention_seconds  = 345600
    redrive = {
      dlq_arn           = "arn:aws:sqs:us-east-2:000000000000:sqs-useast2-demo-history-dlq-dev"
      max_receive_count = 3
    }
    allow_rules = [{
      sid      = "AllowEventsRule"
      rule_arn = "arn:aws:events:us-east-2:000000000000:rule/evb-useast2-demo-dev/evr-useast2-demo-calc-performed-dev"
    }]
  }

  assert {
    condition     = aws_sqs_queue.this.name == "sqs-useast2-demo-history-dev"
    error_message = "name by formula"
  }
  assert {
    condition     = aws_sqs_queue.this.visibility_timeout_seconds == 60 && aws_sqs_queue.this.message_retention_seconds == 345600
    error_message = "M6: visibility 60 and retention 345600"
  }
  assert {
    condition     = jsondecode(aws_sqs_queue.this.redrive_policy) == { deadLetterTargetArn = "arn:aws:sqs:us-east-2:000000000000:sqs-useast2-demo-history-dlq-dev", maxReceiveCount = 3 }
    error_message = "M6: maxReceiveCount 3 to the history DLQ"
  }
  assert {
    condition     = aws_sqs_queue.this.max_message_size == 1048576
    error_message = "M9: explicit 1048576 (the provider default is 262144)"
  }
  assert {
    condition     = aws_sqs_queue.this.kms_master_key_id == "00000000-0000-0000-0000-000000000000" && aws_sqs_queue.this.kms_data_key_reuse_period_seconds == 300
    error_message = "key and reuse period 300"
  }
  assert {
    condition     = output.queue_arn == "arn:aws:sqs:us-east-2:000000000000:sqs-useast2-demo-history-dev"
    error_message = "queue ARN"
  }
  assert {
    condition     = length(aws_cloudwatch_metric_alarm.not_empty) == 0
    error_message = "no not-empty alarm without the alarm input"
  }
}

run "history_queue_policy" {
  command = plan

  variables {
    allow_rules = [{
      sid      = "AllowEventsRule"
      rule_arn = "arn:aws:events:us-east-2:000000000000:rule/evb-useast2-demo-dev/evr-useast2-demo-calc-performed-dev"
    }]
  }

  assert {
    condition = jsondecode(aws_sqs_queue_policy.this.policy).Statement == [
      {
        Sid       = "AllowEventsRule"
        Effect    = "Allow"
        Principal = { Service = "events.amazonaws.com" }
        Action    = "sqs:SendMessage"
        Resource  = "arn:aws:sqs:us-east-2:000000000000:sqs-useast2-demo-history-dev"
        Condition = { ArnEquals = { "aws:SourceArn" = "arn:aws:events:us-east-2:000000000000:rule/evb-useast2-demo-dev/evr-useast2-demo-calc-performed-dev" } }
      },
      {
        Sid       = "DenyInsecureTransport"
        Effect    = "Deny"
        Principal = "*"
        Action    = "sqs:*"
        Resource  = "arn:aws:sqs:us-east-2:000000000000:sqs-useast2-demo-history-dev"
        Condition = { Bool = { "aws:SecureTransport" = "false" } }
      },
    ]
    error_message = "M8: Allow first, then the TLS deny on the queue ARN (not on *)"
  }
  assert {
    condition     = jsondecode(aws_sqs_queue_policy.this.policy).Version == "2012-10-17"
    error_message = "policy version"
  }
}

run "dead_letter_queue" {
  command = plan

  variables {
    descriptor        = "history-dlq"
    retention_seconds = 1209600
    allow_rules = [{
      sid      = "AllowCalculationPerformedRuleDeadLetters"
      rule_arn = "arn:aws:events:us-east-2:000000000000:rule/evb-useast2-demo-dev/evr-useast2-demo-calc-performed-dev"
    }]
    alarm = {
      topic_arn   = "arn:aws:sns:us-east-2:000000000000:sns-useast2-demo-internal-errors-dev"
      description = "Messages found in DLQ sqs-useast2-demo-history-dlq-dev"
    }
  }

  assert {
    condition     = aws_sqs_queue.this.name == "sqs-useast2-demo-history-dlq-dev" && aws_sqs_queue.this.message_retention_seconds == 1209600
    error_message = "M7: DLQ name and retention 1209600"
  }
  assert {
    condition     = output.effective_settings.redrive_dlq_arn == null && output.effective_settings.redrive_max_count == null
    error_message = "a DLQ has no redrive policy"
  }
  assert {
    condition     = aws_sqs_queue.this.max_message_size == 1048576 && aws_sqs_queue.this.kms_data_key_reuse_period_seconds == 300
    error_message = "M9 and M7: size and reuse period"
  }
  assert {
    condition     = [for s in jsondecode(aws_sqs_queue_policy.this.policy).Statement : s.Sid] == ["AllowCalculationPerformedRuleDeadLetters", "DenyInsecureTransport"]
    error_message = "M8: Sids of the DLQ policy"
  }
  assert {
    condition     = length(aws_cloudwatch_metric_alarm.not_empty) == 1
    error_message = "M10: one not-empty alarm"
  }
  assert {
    condition     = aws_cloudwatch_metric_alarm.not_empty[0].alarm_name == "alrm-useast2-demo-history-dlq-not-empty-dev"
    error_message = "M10: alarm name by formula"
  }
  assert {
    condition     = aws_cloudwatch_metric_alarm.not_empty[0].alarm_description == "Messages found in DLQ sqs-useast2-demo-history-dlq-dev"
    error_message = "M10: alarm description of the input"
  }
  assert {
    condition = (
      aws_cloudwatch_metric_alarm.not_empty[0].namespace == "AWS/SQS" &&
      aws_cloudwatch_metric_alarm.not_empty[0].metric_name == "ApproximateNumberOfMessagesVisible" &&
      aws_cloudwatch_metric_alarm.not_empty[0].statistic == "Maximum" &&
      aws_cloudwatch_metric_alarm.not_empty[0].period == 300 &&
      aws_cloudwatch_metric_alarm.not_empty[0].evaluation_periods == 1 &&
      aws_cloudwatch_metric_alarm.not_empty[0].threshold == 0 &&
      aws_cloudwatch_metric_alarm.not_empty[0].comparison_operator == "GreaterThanThreshold" &&
      aws_cloudwatch_metric_alarm.not_empty[0].treat_missing_data == "notBreaching"
    )
    error_message = "M10: Maximum over 300 s, greater than 0, missing data not breaching"
  }
  assert {
    condition     = aws_cloudwatch_metric_alarm.not_empty[0].dimensions == tomap({ QueueName = "sqs-useast2-demo-history-dlq-dev" })
    error_message = "M10: the alarm watches the queue"
  }
  assert {
    condition     = aws_cloudwatch_metric_alarm.not_empty[0].alarm_actions == toset(["arn:aws:sns:us-east-2:000000000000:sns-useast2-demo-internal-errors-dev"])
    error_message = "M10: the alarm notifies the topic"
  }
}

run "default_visibility_matches_the_template" {
  command = plan

  assert {
    condition     = aws_sqs_queue.this.visibility_timeout_seconds == 30 && aws_sqs_queue.this.message_retention_seconds == 345600
    error_message = "defaults equal the SQS defaults of CloudFormation"
  }
}

run "redrive_needs_a_queue_arn" {
  command = plan

  variables {
    redrive = { dlq_arn = "not-an-arn", max_receive_count = 3 }
  }

  expect_failures = [var.redrive]
}

run "rule_arn_must_be_an_event_rule" {
  command = plan

  variables {
    allow_rules = [{ sid = "AllowEventsRule", rule_arn = "arn:aws:sqs:us-east-2:000000000000:x" }]
  }

  expect_failures = [var.allow_rules]
}

# M7: SQS keeps messages for 14 days at most (1209600 s); a longer retention is refused.
run "retention_over_fourteen_days_is_rejected" {
  command = plan

  variables {
    retention_seconds = 1209601
  }

  expect_failures = [var.retention_seconds]
}
