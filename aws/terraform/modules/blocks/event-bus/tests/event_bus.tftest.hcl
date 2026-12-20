# Row M1: bus, account-only policy and archive equal the CloudFormation resources.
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
  context                = "demo"
  region_code            = "useast2"
  env_type               = "dev"
  archive_retention_days = 14
}

run "bus_policy_and_archive" {
  command = plan

  assert {
    condition     = aws_cloudwatch_event_bus.this.name == "evb-useast2-demo-dev" && output.bus_name == "evb-useast2-demo-dev"
    error_message = "bus name by formula"
  }
  assert {
    condition     = output.bus_arn == "arn:aws:events:us-east-2:000000000000:event-bus/evb-useast2-demo-dev"
    error_message = "bus ARN"
  }
  assert {
    condition = jsondecode(aws_cloudwatch_event_bus_policy.this.policy).Statement == [{
      Sid       = "OnlyThisAccountPutsEvents"
      Effect    = "Allow"
      Principal = { AWS = "arn:aws:iam::000000000000:root" }
      Action    = "events:PutEvents"
      Resource  = "arn:aws:events:us-east-2:000000000000:event-bus/evb-useast2-demo-dev"
    }]
    error_message = "only this account puts events on the bus"
  }
  assert {
    condition     = aws_cloudwatch_event_archive.this.name == "evba-useast2-demo-dev" && aws_cloudwatch_event_archive.this.retention_days == 14
    error_message = "archive name by formula and retention from the input"
  }
  assert {
    condition     = aws_cloudwatch_event_archive.this.event_source_arn == output.bus_arn
    error_message = "the archive reads the bus"
  }
}

run "retention_out_of_range_is_rejected" {
  command = plan

  variables {
    archive_retention_days = -1
  }

  expect_failures = [var.archive_retention_days]
}
