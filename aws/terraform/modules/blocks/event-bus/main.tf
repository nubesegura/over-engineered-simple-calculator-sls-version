data "aws_partition" "current" {}

data "aws_region" "current" {}

data "aws_caller_identity" "current" {}

locals {
  bus_name     = "evb-${var.region_code}-${var.context}-${var.env_type}"
  archive_name = "evba-${var.region_code}-${var.context}-${var.env_type}"
  account_root = "arn:${data.aws_partition.current.partition}:iam::${data.aws_caller_identity.current.account_id}:root"
  bus_arn      = "arn:${data.aws_partition.current.partition}:events:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:event-bus/${aws_cloudwatch_event_bus.this.name}"
}

resource "aws_cloudwatch_event_bus" "this" {
  name = local.bus_name
}

# Only principals of this account put events on the bus.
resource "aws_cloudwatch_event_bus_policy" "this" {
  event_bus_name = aws_cloudwatch_event_bus.this.name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "OnlyThisAccountPutsEvents"
      Effect    = "Allow"
      Principal = { AWS = local.account_root }
      Action    = "events:PutEvents"
      Resource  = local.bus_arn
    }]
  })
}

resource "aws_cloudwatch_event_archive" "this" {
  name             = local.archive_name
  event_source_arn = local.bus_arn
  retention_days   = var.archive_retention_days
}
