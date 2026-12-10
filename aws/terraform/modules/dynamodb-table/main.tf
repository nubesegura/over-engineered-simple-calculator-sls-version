data "aws_region" "current" {}

locals {
  # Team naming convention: <acronym>-<region>-<context>[-<descriptor>]-<env-type>
  name_mid   = "${replace(data.aws_region.current.region, "-", "")}-${var.context}"
  table_name = "tb-${local.name_mid}-${var.descriptor}-${var.env_type}"
}

# ---------------------------------------------------------
# DynamoDB table (on-demand capacity)
# Pay per request: no capacity to size or scale, and no cost while idle.
# ---------------------------------------------------------
resource "aws_dynamodb_table" "this" {
  name         = local.table_name
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = var.hash_key
  range_key    = var.range_key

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
      name               = global_secondary_index.value.name
      hash_key           = global_secondary_index.value.hash_key
      range_key          = global_secondary_index.value.range_key
      projection_type    = global_secondary_index.value.projection_type
      non_key_attributes = global_secondary_index.value.non_key_attributes
    }
  }

  server_side_encryption {
    enabled     = true
    kms_key_arn = var.kms_key_arn
  }

  point_in_time_recovery {
    enabled = var.point_in_time_recovery
  }

  dynamic "ttl" {
    for_each = var.ttl_attribute != null ? [var.ttl_attribute] : []
    content {
      attribute_name = ttl.value
      enabled        = true
    }
  }
}

# ---------------------------------------------------------
# Contributor Insights (prod): most accessed and most throttled keys
# ---------------------------------------------------------
resource "aws_dynamodb_contributor_insights" "table" {
  count      = var.contributor_insights_enabled ? 1 : 0
  table_name = aws_dynamodb_table.this.name
}

resource "aws_dynamodb_contributor_insights" "indexes" {
  for_each = var.contributor_insights_enabled ? { for gsi in var.global_secondary_indexes : gsi.name => gsi } : {}

  table_name = aws_dynamodb_table.this.name
  index_name = each.key
}

# ---------------------------------------------------------
# Alarms
# On-demand tables still throttle (per-partition limits, sudden peaks). A throttled
# GSI also throttles the writes to the table, so each index gets its own alarm.
# ---------------------------------------------------------
locals {
  throttle_alarms = merge(
    {
      "read"  = { metric = "ReadThrottleEvents", index = null }
      "write" = { metric = "WriteThrottleEvents", index = null }
    },
    { for gsi in var.global_secondary_indexes : "${gsi.name}-write" => { metric = "WriteThrottleEvents", index = gsi.name } },
    { for gsi in var.global_secondary_indexes : "${gsi.name}-read" => { metric = "ReadThrottleEvents", index = gsi.name } },
  )
}

resource "aws_cloudwatch_metric_alarm" "throttles" {
  for_each = local.throttle_alarms

  alarm_name          = "alrm-${local.name_mid}-${var.descriptor}-${each.key}-throttles-${var.env_type}"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = each.value.metric
  namespace           = "AWS/DynamoDB"
  period              = 60
  statistic           = "Sum"
  threshold           = 0
  treat_missing_data  = "notBreaching"
  alarm_description   = "${each.value.metric} on ${local.table_name}${each.value.index != null ? " (index ${each.value.index})" : ""}"
  alarm_actions       = [var.alarm_topic_arn]

  dimensions = merge(
    { TableName = aws_dynamodb_table.this.name },
    each.value.index != null ? { GlobalSecondaryIndexName = each.value.index } : {},
  )
}
