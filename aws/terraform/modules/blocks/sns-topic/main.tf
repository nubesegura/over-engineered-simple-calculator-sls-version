data "aws_partition" "current" {}

data "aws_region" "current" {}

data "aws_caller_identity" "current" {}

locals {
  topic_name = "sns-${var.region_code}-${var.context}-${var.descriptor}-${var.env_type}"
  # Built from the name of the resource so that dependents wait for the topic and no cycle appears.
  topic_arn      = "arn:${data.aws_partition.current.partition}:sns:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:${aws_sns_topic.this.name}"
  events_service = "events.${data.aws_partition.current.dns_suffix}"
  alarms_service = "cloudwatch.${data.aws_partition.current.dns_suffix}"

  # Policy id in PascalCase from the descriptor, for example internal-errors -> InternalErrorsTopicPolicy.
  policy_id = "${join("", [for p in split("-", var.descriptor) : "${upper(substr(p, 0, 1))}${substr(p, 1, -1)}"])}TopicPolicy"

  # One rule is written as a string and several as a list, the way the CloudFormation template writes one rule.
  publisher_source = jsondecode(length(var.publisher_rule_arns) == 1 ? jsonencode(var.publisher_rule_arns[0]) : jsonencode(var.publisher_rule_arns))

  publisher_statements = length(var.publisher_rule_arns) == 0 ? [] : [{
    Sid       = "AllowEventBridgeRule"
    Effect    = "Allow"
    Principal = { Service = local.events_service }
    Action    = "sns:Publish"
    Resource  = local.topic_arn
    Condition = { ArnEquals = { "aws:SourceArn" = local.publisher_source } }
  }]

  alarm_statements = var.allow_cloudwatch_alarms ? [{
    Sid       = "AllowCloudWatchAlarms"
    Effect    = "Allow"
    Principal = { Service = local.alarms_service }
    Action    = "sns:Publish"
    Resource  = local.topic_arn
    Condition = { StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.current.account_id } }
  }] : []

  deny_statements = [{
    Sid       = "DenyInsecureTransport"
    Effect    = "Deny"
    Principal = "*"
    Action    = ["sns:Publish", "sns:Subscribe"]
    Resource  = local.topic_arn
    Condition = { Bool = { "aws:SecureTransport" = "false" } }
  }]

  topic_policy = {
    Version   = "2012-10-17"
    Id        = local.policy_id
    Statement = concat(local.publisher_statements, local.alarm_statements, local.deny_statements)
  }

  # The address is sensitive, but whether a subscription exists is not.
  has_subscription = nonsensitive(var.email_endpoint != null)
}

resource "aws_sns_topic" "this" {
  name              = local.topic_name
  kms_master_key_id = var.kms_key_id
}

resource "aws_sns_topic_policy" "this" {
  arn    = aws_sns_topic.this.arn
  policy = jsonencode(local.topic_policy)
}

resource "aws_sns_topic_subscription" "email" {
  count = local.has_subscription ? 1 : 0

  topic_arn = aws_sns_topic.this.arn
  protocol  = "email"
  endpoint  = var.email_endpoint
}
