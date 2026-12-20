# Rows K1-K3: the key equals the CloudFormation key (four-statement policy with an Id, no extra tag, same window,
# rotation, alias and description).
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
  context              = "demo"
  region_code          = "useast2"
  env_type             = "dev"
  deletion_window_days = 7
  via_services         = ["sqs", "sns", "dynamodb"]
  service_producers    = ["events.amazonaws.com", "cloudwatch.amazonaws.com"]
  description          = "Main CMK of demo (dev)"
}

run "key_settings_and_alias" {
  command = plan

  assert {
    condition     = aws_kms_key.this.enable_key_rotation == true && aws_kms_key.this.deletion_window_in_days == 7
    error_message = "rotation on and the window of the input"
  }
  assert {
    condition     = aws_kms_key.this.description == "Main CMK of demo (dev)"
    error_message = "description"
  }
  assert {
    condition     = aws_kms_alias.this.name == "alias/kms-useast2-demo-dev"
    error_message = "alias by formula"
  }
  assert {
    condition     = aws_kms_key.this.tags == null
    error_message = "K2: no Name or other tag on the key (the provider default tags carry the five tags)"
  }
}

run "policy_has_the_four_statements" {
  command = plan

  assert {
    condition     = jsondecode(aws_kms_key.this.policy).Id == "MainKeyPolicy" && jsondecode(aws_kms_key.this.policy).Version == "2012-10-17"
    error_message = "K1: policy Id and version"
  }
  assert {
    condition     = [for s in jsondecode(aws_kms_key.this.policy).Statement : s.Sid] == ["KeyAdministration", "KeyUsageByAccountPrincipals", "KeyGrantsForAwsResources", "AwsServiceProducers"]
    error_message = "K1: the four statements in the order of the template (no logs statement)"
  }
}

run "administration_statement" {
  command = plan

  assert {
    condition     = jsondecode(aws_kms_key.this.policy).Statement[0].Principal.AWS == "arn:aws:iam::000000000000:root" && jsondecode(aws_kms_key.this.policy).Statement[0].Resource == "*" && jsondecode(aws_kms_key.this.policy).Statement[0].Effect == "Allow"
    error_message = "K1: administration for the account root, on all resources"
  }
  assert {
    condition = jsondecode(aws_kms_key.this.policy).Statement[0].Action == [
      "kms:Describe*", "kms:PutKeyPolicy", "kms:Create*", "kms:Update*", "kms:Enable*", "kms:RevokeGrant", "kms:List*",
      "kms:Disable*", "kms:Get*", "kms:Delete*", "kms:ScheduleKeyDeletion", "kms:CancelKeyDeletion", "kms:TagResource",
      "kms:UntagResource", "kms:RetireGrant", "kms:RotateKeyOnDemand",
    ]
    error_message = "K1: the team administration list plus RotateKeyOnDemand, no kms:*"
  }
}

run "usage_and_grants_statements" {
  command = plan

  assert {
    condition     = jsondecode(aws_kms_key.this.policy).Statement[1].Action == ["kms:Encrypt", "kms:Decrypt", "kms:ReEncrypt*", "kms:GenerateDataKey*", "kms:DescribeKey"]
    error_message = "K1: usage actions, without CreateGrant"
  }
  assert {
    condition = jsondecode(aws_kms_key.this.policy).Statement[1].Condition == {
      StringEquals = { "kms:ViaService" = ["sqs.us-east-2.amazonaws.com", "sns.us-east-2.amazonaws.com", "dynamodb.us-east-2.amazonaws.com"] }
    }
    error_message = "K1: usage only through sqs, sns and dynamodb of the Region"
  }
  assert {
    condition     = jsondecode(aws_kms_key.this.policy).Statement[2].Action == "kms:CreateGrant"
    error_message = "K1: CreateGrant in its own statement"
  }
  assert {
    condition = jsondecode(aws_kms_key.this.policy).Statement[2].Condition == {
      StringEquals = { "kms:ViaService" = ["sqs.us-east-2.amazonaws.com", "sns.us-east-2.amazonaws.com", "dynamodb.us-east-2.amazonaws.com"] }
      Bool         = { "kms:GrantIsForAWSResource" = "true" }
    }
    error_message = "K1: grants through the services and only for AWS resources"
  }
}

run "service_producers_statement" {
  command = plan

  assert {
    condition     = jsondecode(aws_kms_key.this.policy).Statement[3].Principal == { Service = ["events.amazonaws.com", "cloudwatch.amazonaws.com"] }
    error_message = "K1: events and alarms producers only"
  }
  assert {
    condition     = jsondecode(aws_kms_key.this.policy).Statement[3].Action == ["kms:Decrypt", "kms:GenerateDataKey*"]
    error_message = "K1: producer actions"
  }
  assert {
    condition     = jsondecode(aws_kms_key.this.policy).Statement[3].Condition == { StringEquals = { "aws:SourceAccount" = "000000000000" } }
    error_message = "K1: producers limited to this account"
  }
}

run "production_window" {
  command = plan

  variables {
    deletion_window_days = 30
  }

  assert {
    condition     = aws_kms_key.this.deletion_window_in_days == 30
    error_message = "K3: the window follows the input (30 outside the disposable profile)"
  }
}

run "window_out_of_range_is_rejected" {
  command = plan

  variables {
    deletion_window_days = 6
  }

  expect_failures = [var.deletion_window_days]
}

run "service_producer_must_be_a_principal" {
  command = plan

  variables {
    service_producers = ["events"]
  }

  expect_failures = [var.service_producers]
}
