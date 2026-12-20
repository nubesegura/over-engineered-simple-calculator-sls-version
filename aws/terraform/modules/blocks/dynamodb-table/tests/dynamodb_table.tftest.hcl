# Rows D1 and D2: the table, its protections and its four alarms equal the CloudFormation table.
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
  descriptor  = "history"
  hash_key    = "id"
  attributes = [
    { name = "id", type = "S" },
    { name = "record_type", type = "S" },
    { name = "occurred_at_id", type = "S" },
  ]
  global_secondary_indexes = [
    { name = "by-occurred-at", hash_key = "record_type", range_key = "occurred_at_id" },
  ]
  kms_key_arn            = "arn:aws:kms:us-east-2:000000000000:key/00000000-0000-0000-0000-000000000000"
  point_in_time_recovery = false
  deletion_protection    = false
  contributor_insights   = false
  alarm_topic_arn        = "arn:aws:sns:us-east-2:000000000000:sns-useast2-demo-internal-errors-dev"
}

run "table_shape_and_encryption" {
  command = plan

  assert {
    condition     = aws_dynamodb_table.this.name == "tb-useast2-demo-history-dev" && aws_dynamodb_table.this.billing_mode == "PAY_PER_REQUEST"
    error_message = "D1: name by formula, on-demand"
  }
  assert {
    condition     = aws_dynamodb_table.this.hash_key == "id"
    error_message = "D1: key id"
  }
  assert {
    condition     = toset([for a in aws_dynamodb_table.this.attribute : "${a.name}:${a.type}"]) == toset(["id:S", "record_type:S", "occurred_at_id:S"])
    error_message = "D1: three string attributes"
  }
  assert {
    condition     = length(aws_dynamodb_table.this.global_secondary_index) == 1
    error_message = "D1: one index"
  }
  assert {
    condition     = [for g in aws_dynamodb_table.this.global_secondary_index : g.name][0] == "by-occurred-at" && [for g in aws_dynamodb_table.this.global_secondary_index : g.projection_type][0] == "ALL"
    error_message = "D1: index by-occurred-at projects ALL"
  }
  assert {
    condition     = [for g in aws_dynamodb_table.this.global_secondary_index : [for k in g.key_schema : "${k.attribute_name}:${k.key_type}"]][0] == ["record_type:HASH", "occurred_at_id:RANGE"]
    error_message = "D1: index keys record_type (hash) and occurred_at_id (range)"
  }
  assert {
    condition     = aws_dynamodb_table.this.server_side_encryption[0].enabled == true && aws_dynamodb_table.this.server_side_encryption[0].kms_key_arn == "arn:aws:kms:us-east-2:000000000000:key/00000000-0000-0000-0000-000000000000"
    error_message = "D1: KMS encryption with the main key"
  }
  assert {
    condition     = output.table_arn == "arn:aws:dynamodb:us-east-2:000000000000:table/tb-useast2-demo-history-dev" && output.index_arns == { "by-occurred-at" = "arn:aws:dynamodb:us-east-2:000000000000:table/tb-useast2-demo-history-dev/index/by-occurred-at" }
    error_message = "ARNs of the table and of the index"
  }
}

run "disposable_settings" {
  command = plan

  assert {
    condition     = aws_dynamodb_table.this.point_in_time_recovery[0].enabled == false && aws_dynamodb_table.this.deletion_protection_enabled == false
    error_message = "D1: protections off when the inputs are false"
  }
  assert {
    condition     = length(aws_dynamodb_contributor_insights.table) == 0 && length(aws_dynamodb_contributor_insights.index) == 0
    error_message = "D1: no Contributor Insights when off"
  }
}

run "protected_settings" {
  command = plan

  variables {
    point_in_time_recovery = true
    deletion_protection    = true
    contributor_insights   = true
  }

  assert {
    condition     = aws_dynamodb_table.this.point_in_time_recovery[0].enabled == true && aws_dynamodb_table.this.deletion_protection_enabled == true
    error_message = "D1: point-in-time recovery and deletion protection from the inputs"
  }
  assert {
    condition     = length(aws_dynamodb_contributor_insights.table) == 1 && length(aws_dynamodb_contributor_insights.index) == 1
    error_message = "D1: Contributor Insights on the table and on its index"
  }
  assert {
    condition     = aws_dynamodb_contributor_insights.table[0].table_name == "tb-useast2-demo-history-dev" && aws_dynamodb_contributor_insights.index["by-occurred-at"].index_name == "by-occurred-at"
    error_message = "D1: insights target the table and the index"
  }
}

run "four_throttle_alarms" {
  command = plan

  assert {
    condition     = length(aws_cloudwatch_metric_alarm.throttles) == 4
    error_message = "D2: four alarms"
  }
  assert {
    condition = toset([for a in aws_cloudwatch_metric_alarm.throttles : a.alarm_name]) == toset([
      "alrm-useast2-demo-history-read-throttles-dev",
      "alrm-useast2-demo-history-write-throttles-dev",
      "alrm-useast2-demo-history-by-occurred-at-read-throttles-dev",
      "alrm-useast2-demo-history-by-occurred-at-write-throttles-dev",
    ])
    error_message = "D2: names of the template"
  }
  assert {
    condition = toset([for a in aws_cloudwatch_metric_alarm.throttles : a.alarm_description]) == toset([
      "ReadThrottleEvents on tb-useast2-demo-history-dev",
      "WriteThrottleEvents on tb-useast2-demo-history-dev",
      "ReadThrottleEvents on tb-useast2-demo-history-dev (index by-occurred-at)",
      "WriteThrottleEvents on tb-useast2-demo-history-dev (index by-occurred-at)",
    ])
    error_message = "D2: descriptions of the template"
  }
  assert {
    condition = alltrue([
      for a in aws_cloudwatch_metric_alarm.throttles :
      a.namespace == "AWS/DynamoDB" && a.statistic == "Sum" && a.period == 60 && a.evaluation_periods == 1 &&
      a.threshold == 0 && a.comparison_operator == "GreaterThanThreshold" && a.treat_missing_data == "notBreaching" &&
      a.alarm_actions == toset(["arn:aws:sns:us-east-2:000000000000:sns-useast2-demo-internal-errors-dev"])
    ])
    error_message = "D2: Sum over 60 s, greater than 0, missing data not breaching, notifies the topic"
  }
  assert {
    condition = (
      aws_cloudwatch_metric_alarm.throttles["/read"].metric_name == "ReadThrottleEvents" &&
      aws_cloudwatch_metric_alarm.throttles["/write"].metric_name == "WriteThrottleEvents" &&
      aws_cloudwatch_metric_alarm.throttles["by-occurred-at/read"].metric_name == "ReadThrottleEvents" &&
      aws_cloudwatch_metric_alarm.throttles["by-occurred-at/write"].metric_name == "WriteThrottleEvents"
    )
    error_message = "D2: metric per direction"
  }
  assert {
    condition = (
      aws_cloudwatch_metric_alarm.throttles["/read"].dimensions == tomap({ TableName = "tb-useast2-demo-history-dev" }) &&
      aws_cloudwatch_metric_alarm.throttles["by-occurred-at/write"].dimensions == tomap({ TableName = "tb-useast2-demo-history-dev", GlobalSecondaryIndexName = "by-occurred-at" })
    )
    error_message = "D2: dimensions of the table and of the index"
  }
}

run "hash_key_must_be_an_attribute" {
  command = plan

  variables {
    hash_key = "missing"
  }

  expect_failures = [var.attributes]
}

run "index_key_must_be_an_attribute" {
  command = plan

  variables {
    global_secondary_indexes = [{ name = "by-other", hash_key = "missing" }]
  }

  expect_failures = [var.global_secondary_indexes]
}
