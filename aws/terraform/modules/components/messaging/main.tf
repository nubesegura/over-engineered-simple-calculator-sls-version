locals {
  # CloudFormation passes the key id to the topic and the queues, so the id is cut from the ARN.
  kms_key_id = element(split("/", var.kms_key_arn), 1)

  # Dead-letter queues keep messages for the 14 days that SQS allows at most.
  dlq_retention_seconds = 1209600
}

module "event_bus" {
  source = "git::https://github.com/nubesegura/nubesegura-terraform-modules.git//blocks/aws/event-bus?ref=v1.0.0"

  context     = var.context
  region_code = var.region_code
  env_type    = var.env_type

  archive_retention_days = var.archive_retention_days
}

module "errors_topic" {
  source = "git::https://github.com/nubesegura/nubesegura-terraform-modules.git//blocks/aws/sns-topic?ref=v1.0.0"

  context     = var.context
  region_code = var.region_code
  env_type    = var.env_type

  descriptor              = "internal-errors"
  kms_key_id              = local.kms_key_id
  publisher_rule_arns     = [module.internal_errors_rule.rule_arn]
  allow_cloudwatch_alarms = true
  email_endpoint          = var.alert_email == "" ? null : var.alert_email
}

module "alerts_dlq" {
  source = "git::https://github.com/nubesegura/nubesegura-terraform-modules.git//blocks/aws/sqs-queue?ref=v1.0.0"

  context     = var.context
  region_code = var.region_code
  env_type    = var.env_type

  descriptor        = "alerts-dlq"
  kms_key_id        = local.kms_key_id
  retention_seconds = local.dlq_retention_seconds
  allow_rules = [{
    sid      = "AllowInternalErrorsRuleDeadLetters"
    rule_arn = module.internal_errors_rule.rule_arn
  }]
  alarm = {
    topic_arn   = module.errors_topic.topic_arn
    description = "Internal error alerts could not be delivered to ${module.errors_topic.topic_name}"
  }
}

module "history_dlq" {
  source = "git::https://github.com/nubesegura/nubesegura-terraform-modules.git//blocks/aws/sqs-queue?ref=v1.0.0"

  context     = var.context
  region_code = var.region_code
  env_type    = var.env_type

  descriptor        = "history-dlq"
  kms_key_id        = local.kms_key_id
  retention_seconds = local.dlq_retention_seconds
  allow_rules = [{
    sid      = "AllowCalculationPerformedRuleDeadLetters"
    rule_arn = module.calculation_rule.rule_arn
  }]
  alarm = {
    topic_arn   = module.errors_topic.topic_arn
    description = "Messages found in DLQ sqs-${var.region_code}-${var.context}-history-dlq-${var.env_type}"
  }
}

module "history_queue" {
  source = "git::https://github.com/nubesegura/nubesegura-terraform-modules.git//blocks/aws/sqs-queue?ref=v1.0.0"

  context     = var.context
  region_code = var.region_code
  env_type    = var.env_type

  descriptor         = "history"
  kms_key_id         = local.kms_key_id
  visibility_timeout = var.history_queue.visibility_timeout_seconds
  retention_seconds  = var.history_queue.retention_seconds
  redrive = {
    dlq_arn           = module.history_dlq.queue_arn
    max_receive_count = var.history_queue.max_receive_count
  }
  allow_rules = [{
    sid      = "AllowEventsRule"
    rule_arn = module.calculation_rule.rule_arn
  }]
}

module "internal_errors_rule" {
  source = "git::https://github.com/nubesegura/nubesegura-terraform-modules.git//blocks/aws/eventbridge-rule?ref=v1.0.0"

  context     = var.context
  region_code = var.region_code
  env_type    = var.env_type

  name_descriptor = "internal-errors"
  description     = "Capture internal errors and route to SNS"
  bus_name        = module.event_bus.bus_name
  event_pattern = {
    source      = [var.internal_error_event.source]
    detail-type = [var.internal_error_event.detail_type]
  }
  target = {
    id          = "SnsErrorsTarget"
    arn         = module.errors_topic.topic_arn
    max_age     = 86400
    max_retries = 185
    dlq_arn     = module.alerts_dlq.queue_arn
  }
}

module "calculation_rule" {
  source = "git::https://github.com/nubesegura/nubesegura-terraform-modules.git//blocks/aws/eventbridge-rule?ref=v1.0.0"

  context     = var.context
  region_code = var.region_code
  env_type    = var.env_type

  name_descriptor = "calc-performed"
  description     = "Routes ${var.calculation_event.detail_type} events from ${var.calculation_event.source} to SQS history"
  bus_name        = module.event_bus.bus_name
  event_pattern = {
    source      = [var.calculation_event.source]
    detail-type = [var.calculation_event.detail_type]
  }
  target = {
    id          = "SqsHistoryTarget"
    arn         = module.history_queue.queue_arn
    max_age     = 3600
    max_retries = 10
    dlq_arn     = module.history_dlq.queue_arn
  }
}
