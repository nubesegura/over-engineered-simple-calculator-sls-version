# Rows M2 and M3: the topic and its policy equal the CloudFormation topic; the subscription exists only for a real
# address.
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
  context                 = "demo"
  region_code             = "useast2"
  env_type                = "dev"
  descriptor              = "internal-errors"
  kms_key_id              = "00000000-0000-0000-0000-000000000000"
  publisher_rule_arns     = ["arn:aws:events:us-east-2:000000000000:rule/evb-useast2-demo-dev/evr-useast2-demo-internal-errors-dev"]
  allow_cloudwatch_alarms = true
}

run "topic_and_policy" {
  command = plan

  assert {
    condition     = aws_sns_topic.this.name == "sns-useast2-demo-internal-errors-dev" && aws_sns_topic.this.kms_master_key_id == "00000000-0000-0000-0000-000000000000"
    error_message = "name by formula and the key given"
  }
  assert {
    condition     = output.topic_arn == "arn:aws:sns:us-east-2:000000000000:sns-useast2-demo-internal-errors-dev"
    error_message = "topic ARN"
  }
  assert {
    condition     = jsondecode(aws_sns_topic_policy.this.policy).Id == "InternalErrorsTopicPolicy" && jsondecode(aws_sns_topic_policy.this.policy).Version == "2012-10-17"
    error_message = "M2: policy Id from the descriptor"
  }
  assert {
    condition     = [for s in jsondecode(aws_sns_topic_policy.this.policy).Statement : s.Sid] == ["AllowEventBridgeRule", "AllowCloudWatchAlarms", "DenyInsecureTransport"]
    error_message = "M2: statements and their order"
  }
  assert {
    condition = jsondecode(aws_sns_topic_policy.this.policy).Statement[0] == {
      Sid       = "AllowEventBridgeRule"
      Effect    = "Allow"
      Principal = { Service = "events.amazonaws.com" }
      Action    = "sns:Publish"
      Resource  = "arn:aws:sns:us-east-2:000000000000:sns-useast2-demo-internal-errors-dev"
      Condition = { ArnEquals = { "aws:SourceArn" = "arn:aws:events:us-east-2:000000000000:rule/evb-useast2-demo-dev/evr-useast2-demo-internal-errors-dev" } }
    }
    error_message = "M2: the rule publishes, limited to its own ARN"
  }
  assert {
    condition = jsondecode(aws_sns_topic_policy.this.policy).Statement[1] == {
      Sid       = "AllowCloudWatchAlarms"
      Effect    = "Allow"
      Principal = { Service = "cloudwatch.amazonaws.com" }
      Action    = "sns:Publish"
      Resource  = "arn:aws:sns:us-east-2:000000000000:sns-useast2-demo-internal-errors-dev"
      Condition = { StringEquals = { "aws:SourceAccount" = "000000000000" } }
    }
    error_message = "M2: alarms of the account publish, with SourceAccount only (no aws:SourceArn condition)"
  }
  assert {
    condition = jsondecode(aws_sns_topic_policy.this.policy).Statement[2] == {
      Sid       = "DenyInsecureTransport"
      Effect    = "Deny"
      Principal = "*"
      Action    = ["sns:Publish", "sns:Subscribe"]
      Resource  = "arn:aws:sns:us-east-2:000000000000:sns-useast2-demo-internal-errors-dev"
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }
    error_message = "M2: TLS-only deny"
  }
}

run "no_subscription_without_an_address" {
  command = plan

  assert {
    condition     = length(aws_sns_topic_subscription.email) == 0
    error_message = "M3: a null address creates no subscription"
  }
}

run "subscription_for_a_real_address" {
  command = plan

  variables {
    email_endpoint = "oncall@calc-fixture.dev"
  }

  assert {
    condition     = length(aws_sns_topic_subscription.email) == 1
    error_message = "M3: one subscription"
  }
  assert {
    condition     = aws_sns_topic_subscription.email[0].protocol == "email"
    error_message = "M3: e-mail protocol"
  }
}

run "no_alarm_statement_when_not_allowed" {
  command = plan

  variables {
    allow_cloudwatch_alarms = false
  }

  assert {
    condition     = [for s in jsondecode(aws_sns_topic_policy.this.policy).Statement : s.Sid] == ["AllowEventBridgeRule", "DenyInsecureTransport"]
    error_message = "the alarms statement exists only when allowed"
  }
}

run "several_rules_become_a_list" {
  command = plan

  variables {
    publisher_rule_arns = [
      "arn:aws:events:us-east-2:000000000000:rule/evb-useast2-demo-dev/evr-useast2-demo-a-dev",
      "arn:aws:events:us-east-2:000000000000:rule/evb-useast2-demo-dev/evr-useast2-demo-b-dev",
    ]
  }

  assert {
    condition     = tolist(jsondecode(aws_sns_topic_policy.this.policy).Statement[0].Condition.ArnEquals["aws:SourceArn"]) == var.publisher_rule_arns
    error_message = "several rules are listed"
  }
}

run "example_com_is_rejected" {
  command = plan

  variables {
    email_endpoint = "alerts-dev@example.com"
  }

  expect_failures = [var.email_endpoint]
}

run "example_org_is_rejected" {
  command = plan

  variables {
    email_endpoint = "x@example.org"
  }

  expect_failures = [var.email_endpoint]
}

run "malformed_address_is_rejected" {
  command = plan

  variables {
    email_endpoint = "not-an-address"
  }

  expect_failures = [var.email_endpoint]
}
