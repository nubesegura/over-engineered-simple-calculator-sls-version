data "aws_partition" "current" {}

data "aws_region" "current" {}

data "aws_caller_identity" "current" {}

locals {
  table_name = "tb-${var.region_code}-${var.context}-${var.descriptor}-${var.env_type}"
  table_arn  = "arn:${data.aws_partition.current.partition}:dynamodb:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:table/${aws_dynamodb_table.this.name}"

  direction_label = { read = "Read", write = "Write" }

  # Two throttle alarms for the table and two for each index: a throttled index also throttles table writes.
  alarm_scopes = merge(
    { "" = { index = null, suffix = "" } },
    { for g in var.global_secondary_indexes : g.name => { index = g.name, suffix = " (index ${g.name})" } },
  )
  alarms = merge([
    for key, scope in local.alarm_scopes : {
      for direction in ["read", "write"] : "${key}/${direction}" => {
        name        = "alrm-${var.region_code}-${var.context}-${var.descriptor}-${key == "" ? "" : "${key}-"}${direction}-throttles-${var.env_type}"
        metric      = "${local.direction_label[direction]}ThrottleEvents"
        description = "${local.direction_label[direction]}ThrottleEvents on ${aws_dynamodb_table.this.name}${scope.suffix}"
        dimensions  = scope.index == null ? { TableName = aws_dynamodb_table.this.name } : { TableName = aws_dynamodb_table.this.name, GlobalSecondaryIndexName = scope.index }
      }
    }
  ]...)
}

resource "aws_dynamodb_table" "this" {
  name                        = local.table_name
  billing_mode                = "PAY_PER_REQUEST"
  hash_key                    = var.hash_key
  deletion_protection_enabled = var.deletion_protection

  dynamic "attribute" {
    for_each = var.attributes
    content {
      name = attribute.value.name
      type = attribute.value.type
    }
  }

  dynamic "global_secondary_index" {
    for_each = var.global_secondary_indexes
    content {
      name            = global_secondary_index.value.name
      projection_type = "ALL"

      key_schema {
        attribute_name = global_secondary_index.value.hash_key
        key_type       = "HASH"
      }

      dynamic "key_schema" {
        for_each = global_secondary_index.value.range_key == null ? [] : [global_secondary_index.value.range_key]
        content {
          attribute_name = key_schema.value
          key_type       = "RANGE"
        }
      }
    }
  }

  server_side_encryption {
    enabled     = true
    kms_key_arn = var.kms_key_arn
  }

  point_in_time_recovery {
    enabled = var.point_in_time_recovery
  }
}

# Contributor Insights on the table and on each index; the provider models them as separate resources.
resource "aws_dynamodb_contributor_insights" "table" {
  count = var.contributor_insights ? 1 : 0

  table_name = aws_dynamodb_table.this.name
}

resource "aws_dynamodb_contributor_insights" "index" {
  for_each = var.contributor_insights ? { for g in var.global_secondary_indexes : g.name => g } : {}

  table_name = aws_dynamodb_table.this.name
  index_name = each.value.name
}

resource "aws_cloudwatch_metric_alarm" "throttles" {
  for_each = local.alarms

  alarm_name          = each.value.name
  alarm_description   = each.value.description
  namespace           = "AWS/DynamoDB"
  metric_name         = each.value.metric
  dimensions          = each.value.dimensions
  statistic           = "Sum"
  period              = 60
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [var.alarm_topic_arn]
}
