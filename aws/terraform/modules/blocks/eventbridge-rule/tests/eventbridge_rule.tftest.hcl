# Rows M4 and M5: the rules equal the CloudFormation rules (target Id, raw event, retry, dead-letter queue).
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
  bus_name    = "evb-useast2-demo-dev"
}

run "internal_errors_rule" {
  command = plan

  variables {
    name_descriptor = "internal-errors"
    description     = "Capture internal errors and route to SNS"
    event_pattern = {
      source      = ["calculator.errors"]
      detail-type = ["InternalErrorOccurred"]
    }
    target = {
      id          = "SnsErrorsTarget"
      arn         = "arn:aws:sns:us-east-2:000000000000:sns-useast2-demo-internal-errors-dev"
      max_age     = 86400
      max_retries = 185
      dlq_arn     = "arn:aws:sqs:us-east-2:000000000000:sqs-useast2-demo-alerts-dlq-dev"
    }
  }

  assert {
    condition     = aws_cloudwatch_event_rule.this.name == "evr-useast2-demo-internal-errors-dev" && aws_cloudwatch_event_rule.this.event_bus_name == "evb-useast2-demo-dev"
    error_message = "name by formula on the bus"
  }
  assert {
    condition     = aws_cloudwatch_event_rule.this.description == "Capture internal errors and route to SNS"
    error_message = "description"
  }
  assert {
    condition     = jsondecode(aws_cloudwatch_event_rule.this.event_pattern) == { source = ["calculator.errors"], detail-type = ["InternalErrorOccurred"] }
    error_message = "event pattern"
  }
  assert {
    condition     = aws_cloudwatch_event_target.this.target_id == "SnsErrorsTarget"
    error_message = "M4: target Id SnsErrorsTarget"
  }
  assert {
    condition     = length(aws_cloudwatch_event_target.this.input_transformer) == 0 && aws_cloudwatch_event_target.this.input == null && aws_cloudwatch_event_target.this.input_path == null
    error_message = "M4: the raw event reaches the target (no input transformer)"
  }
  assert {
    condition     = aws_cloudwatch_event_target.this.retry_policy[0].maximum_event_age_in_seconds == 86400 && aws_cloudwatch_event_target.this.retry_policy[0].maximum_retry_attempts == 185
    error_message = "M4: retry 86400 s and 185 attempts"
  }
  assert {
    condition     = aws_cloudwatch_event_target.this.dead_letter_config[0].arn == "arn:aws:sqs:us-east-2:000000000000:sqs-useast2-demo-alerts-dlq-dev"
    error_message = "M4: dead-letter queue of the alerts"
  }
  assert {
    condition     = output.rule_arn == "arn:aws:events:us-east-2:000000000000:rule/evb-useast2-demo-dev/evr-useast2-demo-internal-errors-dev"
    error_message = "rule ARN includes the bus"
  }
}

run "history_rule" {
  command = plan

  variables {
    name_descriptor = "calc-performed"
    description     = "Routes CalculationPerformed events from calculator.core to SQS history"
    event_pattern = {
      source      = ["calculator.core"]
      detail-type = ["CalculationPerformed"]
    }
    target = {
      id          = "SqsHistoryTarget"
      arn         = "arn:aws:sqs:us-east-2:000000000000:sqs-useast2-demo-history-dev"
      max_age     = 3600
      max_retries = 10
      dlq_arn     = "arn:aws:sqs:us-east-2:000000000000:sqs-useast2-demo-history-dlq-dev"
    }
  }

  assert {
    condition     = aws_cloudwatch_event_rule.this.name == "evr-useast2-demo-calc-performed-dev"
    error_message = "M5: name calc-performed"
  }
  assert {
    condition     = aws_cloudwatch_event_rule.this.description == "Routes CalculationPerformed events from calculator.core to SQS history"
    error_message = "M5: description of the template"
  }
  assert {
    condition     = aws_cloudwatch_event_target.this.target_id == "SqsHistoryTarget"
    error_message = "M5: target Id SqsHistoryTarget"
  }
  assert {
    condition     = aws_cloudwatch_event_target.this.retry_policy[0].maximum_event_age_in_seconds == 3600 && aws_cloudwatch_event_target.this.retry_policy[0].maximum_retry_attempts == 10
    error_message = "M5: retry 3600 s and 10 attempts"
  }
  assert {
    condition     = aws_cloudwatch_event_target.this.dead_letter_config[0].arn == "arn:aws:sqs:us-east-2:000000000000:sqs-useast2-demo-history-dlq-dev"
    error_message = "M5: dead-letter queue of the history"
  }
}

run "retry_out_of_range_is_rejected" {
  command = plan

  variables {
    name_descriptor = "calc-performed"
    description     = "x"
    event_pattern   = { source = ["a"] }
    target = {
      id          = "T"
      arn         = "arn:aws:sqs:us-east-2:000000000000:q"
      max_age     = 30
      max_retries = 10
      dlq_arn     = "arn:aws:sqs:us-east-2:000000000000:d"
    }
  }

  expect_failures = [var.target]
}
