data "aws_partition" "current" {}

data "aws_region" "current" {}

data "aws_caller_identity" "current" {}

locals {
  # The boundary is never created here (account baseline). Its ARN is built from the name, so the deploy role needs no
  # iam:ListPolicies/GetPolicy; a missing policy fails when IAM creates the role.
  boundary_policy_arn = "arn:${data.aws_partition.current.partition}:iam::${data.aws_caller_identity.current.account_id}:policy/${var.permissions_boundary_name}"
  function_name       = "fnc-${var.region_code}-${var.context}-${var.service}-${var.env_type}"
  policy_name         = "iamp-${var.region_code}-${var.context}-${var.service}-${var.env_type}"
  log_group_name      = "/aws/lambda/${local.function_name}"
  # CloudFormation returns the log group ARN with the trailing ":*" and the template uses it as is.
  log_group_policy_arn = "arn:${data.aws_partition.current.partition}:logs:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:log-group:${local.log_group_name}:*"

  # Own-log statement, trace statement only with tracing (X-Ray actions have no resource type), then the given ones.
  own_statements = [{
    sid       = "WriteOwnLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = [local.log_group_policy_arn]
    condition = {}
  }]
  trace_statements = var.tracing ? [{
    sid       = "WriteTraces"
    actions   = ["xray:PutTraceSegments", "xray:PutTelemetryRecords"]
    resources = ["*"]
    condition = {}
  }] : []
  all_statements = concat(local.own_statements, local.trace_statements, var.statements)

  # IAM keeps one value as a string and several as a list; the template writes it that way, so the same here.
  policy_statements = [for s in local.all_statements : merge(
    {
      Sid      = s.sid
      Effect   = "Allow"
      Action   = { one = try(s.actions[0], null), many = s.actions }[length(s.actions) == 1 ? "one" : "many"]
      Resource = { one = try(s.resources[0], null), many = s.resources }[length(s.resources) == 1 ? "one" : "many"]
    },
    length(s.condition) == 0 ? {} : {
      Condition = { for operator, pairs in s.condition : operator => { for key, values in pairs : key => { one = try(values[0], null), many = values }[length(values) == 1 ? "one" : "many"] } }
    }
  )]

  alarms = {
    errors    = { metric = "Errors", label = "Errors" }
    throttles = { metric = "Throttles", label = "Throttles" }
  }
}

# The execution role carries the boundary and one inline policy; no managed policy is attached.
resource "aws_iam_role" "this" {
  name                 = "iamr-${var.region_code}-${var.context}-${var.service}-${var.env_type}"
  description          = "Execution role of the ${var.service} function (${var.env_type})"
  max_session_duration = 3600
  permissions_boundary = local.boundary_policy_arn

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "this" {
  name = local.policy_name
  role = aws_iam_role.this.id

  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = local.policy_statements
  })
}

# No customer managed key on the log group: the service-managed key is enough for these logs (control CW-07).
resource "aws_cloudwatch_log_group" "this" {
  name              = local.log_group_name
  retention_in_days = var.log_retention_days
}

# The package is a reference to a stored object; source_code_hash is the SHA-256 of that object.
resource "aws_lambda_function" "this" {
  function_name    = local.function_name
  role             = aws_iam_role.this.arn
  runtime          = var.runtime
  architectures    = [var.architecture]
  handler          = var.handler
  memory_size      = var.memory_mb
  timeout          = var.timeout_s
  s3_bucket        = var.artifact.bucket
  s3_key           = var.artifact.key
  source_code_hash = var.artifact.sha256_b64
  publish          = true
  layers           = var.layers

  tracing_config {
    mode = var.tracing ? "Active" : "PassThrough"
  }

  logging_config {
    log_format = "JSON"
    log_group  = aws_cloudwatch_log_group.this.name
  }

  environment {
    variables = var.environment
  }

  depends_on = [aws_iam_role_policy.this]
}

# The alias has no description, as the alias that SAM publishes.
resource "aws_lambda_alias" "live" {
  name             = "live"
  function_name    = aws_lambda_function.this.function_name
  function_version = aws_lambda_function.this.version
}

resource "aws_lambda_event_source_mapping" "queue" {
  count = var.sqs_source == null ? 0 : 1

  event_source_arn                   = var.sqs_source.queue_arn
  function_name                      = aws_lambda_alias.live.arn
  batch_size                         = var.sqs_source.batch_size
  maximum_batching_window_in_seconds = var.sqs_source.maximum_batching_window_s
  function_response_types            = ["ReportBatchItemFailures"]

  scaling_config {
    maximum_concurrency = var.sqs_source.maximum_concurrency
  }
}

resource "aws_cloudwatch_metric_alarm" "this" {
  for_each = local.alarms

  alarm_name          = "alrm-${var.region_code}-${var.context}-${var.service}-${each.key}-${var.env_type}"
  alarm_description   = "${each.value.label} on the live alias of ${var.service}"
  namespace           = "AWS/Lambda"
  metric_name         = each.value.metric
  statistic           = "Sum"
  period              = 60
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [var.alarm_topic_arn]

  dimensions = {
    FunctionName = aws_lambda_function.this.function_name
    Resource     = "${aws_lambda_function.this.function_name}:${aws_lambda_alias.live.name}"
  }
}
