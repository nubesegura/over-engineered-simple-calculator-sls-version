output "function_name" {
  description = "Function name."
  value       = aws_lambda_function.this.function_name
}

output "alias_arn" {
  description = "ARN of the live alias."
  value       = aws_lambda_alias.live.arn
}

output "alias_invoke_arn" {
  description = "Invoke ARN of the live alias."
  value       = aws_lambda_alias.live.invoke_arn
}

output "role_arn" {
  description = "Execution role ARN."
  value       = aws_iam_role.this.arn
}

output "log_group_arn" {
  description = "Log group ARN."
  value       = aws_cloudwatch_log_group.this.arn
}

output "effective_settings" {
  description = "Settings the function was configured with (read by the unit tests of the components)."
  value = {
    function_name        = aws_lambda_function.this.function_name
    runtime              = aws_lambda_function.this.runtime
    architectures        = aws_lambda_function.this.architectures
    memory_size          = aws_lambda_function.this.memory_size
    timeout              = aws_lambda_function.this.timeout
    handler              = aws_lambda_function.this.handler
    publish              = aws_lambda_function.this.publish
    description          = aws_lambda_function.this.description
    kms_key_arn          = aws_lambda_function.this.kms_key_arn
    layer_count          = length(var.layers)
    environment          = var.environment
    s3_bucket            = aws_lambda_function.this.s3_bucket
    s3_key               = aws_lambda_function.this.s3_key
    source_code_hash     = aws_lambda_function.this.source_code_hash
    tracing_mode         = one(aws_lambda_function.this.tracing_config).mode
    log_format           = one(aws_lambda_function.this.logging_config).log_format
    log_group            = one(aws_lambda_function.this.logging_config).log_group
    log_group_retention  = aws_cloudwatch_log_group.this.retention_in_days
    log_group_kms_key_id = aws_cloudwatch_log_group.this.kms_key_id
    role_name            = aws_iam_role.this.name
    role_description     = aws_iam_role.this.description
    role_session_seconds = aws_iam_role.this.max_session_duration
    role_boundary        = aws_iam_role.this.permissions_boundary
    boundary_policy_arn  = local.boundary_policy_arn
    role_inline_policies = 1
    policy_name          = aws_iam_role_policy.this.name
    policy_document      = jsondecode(aws_iam_role_policy.this.policy)
    alias_name           = aws_lambda_alias.live.name
    alias_description    = aws_lambda_alias.live.description
    mapping = var.sqs_source == null ? null : {
      batch_size          = aws_lambda_event_source_mapping.queue[0].batch_size
      batching_window     = aws_lambda_event_source_mapping.queue[0].maximum_batching_window_in_seconds
      response_types      = aws_lambda_event_source_mapping.queue[0].function_response_types
      maximum_concurrency = one(aws_lambda_event_source_mapping.queue[0].scaling_config).maximum_concurrency
    }
    alarms = { for k, a in aws_cloudwatch_metric_alarm.this : k => {
      name         = a.alarm_name
      description  = a.alarm_description
      metric_name  = a.metric_name
      namespace    = a.namespace
      statistic    = a.statistic
      period       = a.period
      threshold    = a.threshold
      operator     = a.comparison_operator
      missing_data = a.treat_missing_data
      dimensions   = a.dimensions
      actions      = a.alarm_actions
    } }
  }
}
