data "aws_region" "current" {}
data "aws_caller_identity" "current" {}

locals {
  # Team naming convention: <acronym>-<region>-<context>[-<descriptor>]-<env-type>
  name_mid      = "${replace(data.aws_region.current.region, "-", "")}-${var.context}"
  function_name = "fnc-${local.name_mid}-${var.service_name}-${var.env_type}"

  iam_policy_statements = concat(var.iam_policy_statements, var.extra_iam_policy_statements)
}

# ---------------------------------------------------------
# Packaging
# ---------------------------------------------------------
data "archive_file" "lambda_zip" {
  type        = "zip"
  source_dir  = var.source_dir
  output_path = "${path.module}/.terraform/archives/${local.function_name}.zip"
}

# ---------------------------------------------------------
# IAM Role
# ---------------------------------------------------------
resource "aws_iam_role" "lambda" {
  name = "role-${local.name_mid}-${var.service_name}-${var.env_type}"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Action    = "sts:AssumeRole"
        Effect    = "Allow"
        Principal = { Service = "lambda.amazonaws.com" }
      }
    ]
  })
}

resource "aws_iam_role_policy_attachment" "basic" {
  role       = aws_iam_role.lambda.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy_attachment" "vpc" {
  count      = var.vpc_config != null ? 1 : 0
  role       = aws_iam_role.lambda.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaVPCAccessExecutionRole"
}

resource "aws_iam_role_policy_attachment" "xray" {
  count      = var.enable_xray ? 1 : 0
  role       = aws_iam_role.lambda.name
  policy_arn = "arn:aws:iam::aws:policy/AWSXRayDaemonWriteAccess"
}

resource "aws_iam_role_policy" "custom" {
  count = length(local.iam_policy_statements) > 0 ? 1 : 0
  name  = "CustomPermissions"
  role  = aws_iam_role.lambda.id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = local.iam_policy_statements
  })
}

# ---------------------------------------------------------
# CloudWatch Logs
# ---------------------------------------------------------
resource "aws_cloudwatch_log_group" "lambda" {
  name              = "/aws/lambda/${local.function_name}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn
}

# ---------------------------------------------------------
# Lambda Function & Alias
# ---------------------------------------------------------
resource "aws_lambda_function" "this" {
  function_name = local.function_name
  role          = aws_iam_role.lambda.arn
  handler       = var.handler
  runtime       = "python3.14"
  architectures = ["arm64"]
  memory_size   = var.memory_size
  timeout       = var.timeout
  publish       = true

  filename         = data.archive_file.lambda_zip.output_path
  source_code_hash = data.archive_file.lambda_zip.output_base64sha256

  # Third-party dependencies (Powertools, boto3...) come from layers built from the
  # pinned requirements files.
  layers = var.layers

  dynamic "vpc_config" {
    for_each = var.vpc_config != null ? [var.vpc_config] : []
    content {
      subnet_ids         = vpc_config.value.subnet_ids
      security_group_ids = vpc_config.value.security_group_ids
    }
  }

  environment {
    variables = merge(var.environment_variables, var.extra_environment_variables, {
      # Powertools Tracer does not try to send traces when X-Ray is off.
      POWERTOOLS_TRACE_DISABLED = tostring(!var.enable_xray)
    })
  }

  tracing_config {
    mode = var.enable_xray ? "Active" : "PassThrough"
  }

  # Platform logs (START/END/REPORT) in JSON too; Powertools already writes JSON lines.
  logging_config {
    log_format = "JSON"
    log_group  = aws_cloudwatch_log_group.lambda.name
  }

  depends_on = [aws_cloudwatch_log_group.lambda]
}

resource "aws_lambda_alias" "live" {
  name             = "live"
  description      = "Live alias"
  function_name    = aws_lambda_function.this.function_name
  function_version = aws_lambda_function.this.version
}

# ---------------------------------------------------------
# Event Source Mapping (SQS)
# ---------------------------------------------------------
resource "aws_lambda_event_source_mapping" "sqs" {
  count            = var.sqs_event_source != null ? 1 : 0
  event_source_arn = var.sqs_event_source.queue_arn
  function_name    = aws_lambda_alias.live.arn
  batch_size       = var.sqs_event_source.batch_size

  maximum_batching_window_in_seconds = var.sqs_event_source.maximum_batching_window_in_seconds
  function_response_types            = ["ReportBatchItemFailures"]

  # Caps the consumer's concurrent invocations (smooths the write rate on the table).
  scaling_config {
    maximum_concurrency = var.sqs_event_source.maximum_concurrency
  }
}

# ---------------------------------------------------------
# Alarms
# ---------------------------------------------------------
resource "aws_cloudwatch_metric_alarm" "errors" {
  alarm_name          = "alrm-${local.name_mid}-${var.service_name}-errors-${var.env_type}"
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  evaluation_periods  = 1
  metric_name         = "Errors"
  namespace           = "AWS/Lambda"
  period              = 60
  statistic           = "Sum"
  threshold           = 0
  alarm_actions       = [var.alarm_topic_arn]

  dimensions = {
    FunctionName = aws_lambda_function.this.function_name
    Resource     = "${aws_lambda_function.this.function_name}:${aws_lambda_alias.live.name}"
  }
}

resource "aws_cloudwatch_metric_alarm" "throttles" {
  alarm_name          = "alrm-${local.name_mid}-${var.service_name}-throttles-${var.env_type}"
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  evaluation_periods  = 1
  metric_name         = "Throttles"
  namespace           = "AWS/Lambda"
  period              = 60
  statistic           = "Sum"
  threshold           = 0
  alarm_actions       = [var.alarm_topic_arn]

  dimensions = {
    FunctionName = aws_lambda_function.this.function_name
    Resource     = "${aws_lambda_function.this.function_name}:${aws_lambda_alias.live.name}"
  }
}
