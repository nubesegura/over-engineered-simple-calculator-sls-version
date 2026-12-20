data "aws_partition" "current" {}

data "aws_region" "current" {}

data "aws_caller_identity" "current" {}

locals {
  rule_name = "evr-${var.region_code}-${var.context}-${var.name_descriptor}-${var.env_type}"
  # Built from the name of the resource so that policies of the target and the dead-letter queue can name the
  # rule without a cycle.
  rule_arn = "arn:${data.aws_partition.current.partition}:events:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:rule/${var.bus_name}/${aws_cloudwatch_event_rule.this.name}"
}

resource "aws_cloudwatch_event_rule" "this" {
  name           = local.rule_name
  description    = var.description
  event_bus_name = var.bus_name
  event_pattern  = jsonencode(var.event_pattern)
}

# The raw event reaches the target (no input transformer); failed deliveries retry and then go to the queue.
resource "aws_cloudwatch_event_target" "this" {
  rule           = aws_cloudwatch_event_rule.this.name
  event_bus_name = var.bus_name
  target_id      = var.target.id
  arn            = var.target.arn

  retry_policy {
    maximum_event_age_in_seconds = var.target.max_age
    maximum_retry_attempts       = var.target.max_retries
  }

  dead_letter_config {
    arn = var.target.dlq_arn
  }
}
