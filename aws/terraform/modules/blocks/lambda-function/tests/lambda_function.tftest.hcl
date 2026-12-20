# Rows F1, F4-F6, R1, R2, G1: the function, its role and policy, log group, alias, queue mapping and alarms equal
# the CloudFormation resources.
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
  context                   = "demo"
  region_code               = "useast2"
  env_type                  = "dev"
  service                   = "history-writer"
  runtime                   = "python3.14"
  architecture              = "arm64"
  memory_mb                 = 256
  timeout_s                 = 10
  tracing                   = true
  log_retention_days        = 90
  permissions_boundary_name = "iamp-useast2-baseline-boundary-org"
  layers                    = ["arn:aws:lambda:us-east-2:000000000000:layer:lyr-useast2-demo-base-dev:1"]
  alarm_topic_arn           = "arn:aws:sns:us-east-2:000000000000:sns-useast2-demo-internal-errors-dev"
  environment               = { SERVICE_NAME = "history-writer" }
  artifact = {
    bucket     = "example-artifacts"
    key        = "example/dev/terraform/history-writer-0123456789abcdef.zip"
    sha256_b64 = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
  }
  statements = [
    { sid = "PublishEvents", actions = ["events:PutEvents"], resources = ["arn:aws:events:us-east-2:000000000000:event-bus/evb-useast2-demo-dev"] },
    { sid = "ConsumeHistoryQueue", actions = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"], resources = ["arn:aws:sqs:us-east-2:000000000000:sqs-useast2-demo-history-dev"] },
    {
      sid       = "DecryptQueueAndTable"
      actions   = ["kms:Decrypt", "kms:GenerateDataKey"]
      resources = ["arn:aws:kms:us-east-2:000000000000:key/00000000-0000-0000-0000-000000000000"]
      condition = { StringEquals = { "kms:ViaService" = ["sqs.us-east-2.amazonaws.com", "dynamodb.us-east-2.amazonaws.com"] } }
    },
    {
      sid       = "DecryptTable"
      actions   = ["kms:Decrypt"]
      resources = ["arn:aws:kms:us-east-2:000000000000:key/00000000-0000-0000-0000-000000000000"]
      condition = { StringEquals = { "kms:ViaService" = ["dynamodb.us-east-2.amazonaws.com"] } }
    },
  ]
  sqs_source = {
    queue_arn                 = "arn:aws:sqs:us-east-2:000000000000:sqs-useast2-demo-history-dev"
    batch_size                = 10
    maximum_concurrency       = 5
    maximum_batching_window_s = 0
  }
}

run "function_settings" {
  command = plan

  assert {
    condition     = aws_lambda_function.this.function_name == "fnc-useast2-demo-history-writer-dev" && aws_lambda_function.this.runtime == "python3.14"
    error_message = "F1: name by formula, python3.14"
  }
  assert {
    condition     = aws_lambda_function.this.architectures == tolist(["arm64"]) && aws_lambda_function.this.memory_size == 256 && aws_lambda_function.this.timeout == 10 && aws_lambda_function.this.handler == "handler.handler"
    error_message = "F1: arm64, 256 MB, handler.handler, timeout 10"
  }
  assert {
    condition     = aws_lambda_function.this.publish == true && aws_lambda_function.this.description == null && aws_lambda_function.this.kms_key_arn == null
    error_message = "F1: published versions, no description, no environment key"
  }
  assert {
    condition     = aws_lambda_function.this.s3_bucket == "example-artifacts" && aws_lambda_function.this.s3_key == "example/dev/terraform/history-writer-0123456789abcdef.zip" && aws_lambda_function.this.source_code_hash == "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=" && aws_lambda_function.this.filename == null
    error_message = "F3: code is a stored object with its SHA-256, no local file"
  }
  assert {
    condition     = one(aws_lambda_function.this.tracing_config).mode == "Active"
    error_message = "F1: tracing Active when enabled"
  }
  assert {
    condition     = one(aws_lambda_function.this.logging_config).log_format == "JSON" && one(aws_lambda_function.this.logging_config).log_group == "/aws/lambda/fnc-useast2-demo-history-writer-dev"
    error_message = "F1: JSON logs to the own group"
  }
  assert {
    condition     = length(aws_lambda_function.this.layers) == 1
    error_message = "F1: one layer"
  }
}

run "tracing_off_passes_through" {
  command = plan

  variables {
    tracing = false
  }

  assert {
    condition     = one(aws_lambda_function.this.tracing_config).mode == "PassThrough"
    error_message = "F1: PassThrough without tracing"
  }
  assert {
    condition     = !contains([for s in jsondecode(aws_iam_role_policy.this.policy).Statement : s.Sid], "WriteTraces")
    error_message = "R2: WriteTraces only with tracing"
  }
}

run "role_equals_cloudformation" {
  command = plan

  assert {
    condition     = aws_iam_role.this.name == "iamr-useast2-demo-history-writer-dev" && aws_iam_role.this.description == "Execution role of the history-writer function (dev)" && aws_iam_role.this.max_session_duration == 3600
    error_message = "R1: name, description and session of the template"
  }
  assert {
    condition     = aws_iam_role.this.permissions_boundary == "arn:aws:iam::000000000000:policy/iamp-useast2-baseline-boundary-org"
    error_message = "R1: boundary ARN built from account and policy name"
  }
  assert {
    condition     = jsondecode(aws_iam_role.this.assume_role_policy) == { Version = "2012-10-17", Statement = [{ Effect = "Allow", Principal = { Service = "lambda.amazonaws.com" }, Action = "sts:AssumeRole" }] }
    error_message = "R1: trust policy of the template"
  }
}

run "policy_equals_cloudformation" {
  command = plan

  assert {
    condition     = aws_iam_role_policy.this.name == "iamp-useast2-demo-history-writer-dev"
    error_message = "R2: inline policy name iamp-..."
  }
  assert {
    condition     = [for s in jsondecode(aws_iam_role_policy.this.policy).Statement : s.Sid] == ["WriteOwnLogs", "WriteTraces", "PublishEvents", "ConsumeHistoryQueue", "DecryptQueueAndTable", "DecryptTable"]
    error_message = "R2: Sids and order of the template (own logs, traces, then the given ones)"
  }
  assert {
    condition     = jsondecode(aws_iam_role_policy.this.policy).Statement[0] == { Sid = "WriteOwnLogs", Effect = "Allow", Action = ["logs:CreateLogStream", "logs:PutLogEvents"], Resource = "arn:aws:logs:us-east-2:000000000000:log-group:/aws/lambda/fnc-useast2-demo-history-writer-dev:*" }
    error_message = "R2: WriteOwnLogs on the log group ARN with the trailing :*"
  }
  assert {
    condition     = jsondecode(aws_iam_role_policy.this.policy).Statement[1] == { Sid = "WriteTraces", Effect = "Allow", Action = ["xray:PutTraceSegments", "xray:PutTelemetryRecords"], Resource = "*" }
    error_message = "R2: WriteTraces on *"
  }
  assert {
    condition     = jsondecode(aws_iam_role_policy.this.policy).Statement[2] == { Sid = "PublishEvents", Effect = "Allow", Action = "events:PutEvents", Resource = "arn:aws:events:us-east-2:000000000000:event-bus/evb-useast2-demo-dev" }
    error_message = "R2: one action and one resource are written as strings, as in the template"
  }
  assert {
    condition     = jsondecode(aws_iam_role_policy.this.policy).Statement[4] == { Sid = "DecryptQueueAndTable", Effect = "Allow", Action = ["kms:Decrypt", "kms:GenerateDataKey"], Resource = "arn:aws:kms:us-east-2:000000000000:key/00000000-0000-0000-0000-000000000000", Condition = { StringEquals = { "kms:ViaService" = ["sqs.us-east-2.amazonaws.com", "dynamodb.us-east-2.amazonaws.com"] } } }
    error_message = "R2: writer decrypt statement with two ViaService values"
  }
  assert {
    condition     = jsondecode(aws_iam_role_policy.this.policy).Statement[5].Condition == { StringEquals = { "kms:ViaService" = "dynamodb.us-east-2.amazonaws.com" } }
    error_message = "R2: reader decrypt statement keeps one ViaService value as a string"
  }
}

run "log_group_without_cmk" {
  command = plan

  assert {
    condition     = aws_cloudwatch_log_group.this.name == "/aws/lambda/fnc-useast2-demo-history-writer-dev" && aws_cloudwatch_log_group.this.retention_in_days == 90
    error_message = "G1: own log group with the retention given"
  }
  assert {
    condition     = aws_cloudwatch_log_group.this.kms_key_id == null
    error_message = "G1: no customer managed key (CW-07)"
  }
}

run "alias_and_mapping" {
  command = plan

  assert {
    condition     = aws_lambda_alias.live.name == "live" && aws_lambda_alias.live.description == null
    error_message = "F4: alias live with an empty description"
  }
  assert {
    condition     = length(aws_lambda_event_source_mapping.queue) == 1 && aws_lambda_event_source_mapping.queue[0].batch_size == 10 && aws_lambda_event_source_mapping.queue[0].maximum_batching_window_in_seconds == 0
    error_message = "F5: batch 10, window 0"
  }
  assert {
    condition     = aws_lambda_event_source_mapping.queue[0].function_response_types == toset(["ReportBatchItemFailures"]) && one(aws_lambda_event_source_mapping.queue[0].scaling_config).maximum_concurrency == 5
    error_message = "F5: ReportBatchItemFailures and maximum concurrency 5"
  }
}

run "no_mapping_without_a_queue" {
  command = plan

  variables {
    sqs_source = null
  }

  assert {
    condition     = length(aws_lambda_event_source_mapping.queue) == 0
    error_message = "F5: no mapping for a function without a queue"
  }
}

run "alarms_equal_cloudformation" {
  command = plan

  assert {
    condition     = length(aws_cloudwatch_metric_alarm.this) == 2
    error_message = "F6: two alarms per function"
  }
  assert {
    condition     = aws_cloudwatch_metric_alarm.this["errors"].alarm_name == "alrm-useast2-demo-history-writer-errors-dev" && aws_cloudwatch_metric_alarm.this["errors"].alarm_description == "Errors on the live alias of history-writer" && aws_cloudwatch_metric_alarm.this["errors"].metric_name == "Errors"
    error_message = "F6: errors alarm name, description and metric"
  }
  assert {
    condition     = aws_cloudwatch_metric_alarm.this["throttles"].alarm_name == "alrm-useast2-demo-history-writer-throttles-dev" && aws_cloudwatch_metric_alarm.this["throttles"].alarm_description == "Throttles on the live alias of history-writer" && aws_cloudwatch_metric_alarm.this["throttles"].metric_name == "Throttles"
    error_message = "F6: throttles alarm name, description and metric"
  }
  assert {
    condition = alltrue([for a in aws_cloudwatch_metric_alarm.this :
      a.namespace == "AWS/Lambda" && a.statistic == "Sum" && a.period == 60 && a.evaluation_periods == 1 && a.threshold == 0 &&
    a.comparison_operator == "GreaterThanThreshold" && a.treat_missing_data == "notBreaching" && a.alarm_actions == toset(["arn:aws:sns:us-east-2:000000000000:sns-useast2-demo-internal-errors-dev"])])
    error_message = "F6: Sum, 60 s, threshold 0, notBreaching, topic action"
  }
  assert {
    condition     = aws_cloudwatch_metric_alarm.this["errors"].dimensions == tomap({ FunctionName = "fnc-useast2-demo-history-writer-dev", Resource = "fnc-useast2-demo-history-writer-dev:live" })
    error_message = "F6: dimensions FunctionName and Resource on the live alias"
  }
}

run "rejects_bad_inputs" {
  command = plan

  variables {
    log_retention_days = 10
    architecture       = "mips"
  }

  expect_failures = [var.log_retention_days, var.architecture]
}

# R1: a role without the baseline boundary name pattern is refused, so the deploy role cannot be asked to create an
# unbounded role.
run "boundary_name_must_be_the_baseline_pattern" {
  command = plan

  variables {
    permissions_boundary_name = "role-useast2-demo-boundary"
  }

  expect_failures = [var.permissions_boundary_name]
}

# F3: the code comes from an S3 object whose SHA-256 must be a base64 value of 44 characters.
run "artifact_checksum_must_be_base64_sha256" {
  command = plan

  variables {
    artifact = {
      bucket     = "example-artifacts"
      key        = "example/dev/terraform/history-writer-0123456789abcdef.zip"
      sha256_b64 = "not-a-checksum"
    }
  }

  expect_failures = [var.artifact]
}

# F5: a batching window above the SQS limit of 300 seconds is refused (CloudFormation uses 0).
run "batching_window_over_the_limit_is_rejected" {
  command = plan

  variables {
    sqs_source = {
      queue_arn                 = "arn:aws:sqs:us-east-2:000000000000:sqs-useast2-demo-history-dev"
      batch_size                = 10
      maximum_concurrency       = 5
      maximum_batching_window_s = 301
    }
  }

  expect_failures = [var.sqs_source]
}
