# Security component: rows K1-K3 as wired by the component (the policy itself is tested in the block).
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
  # Post-apply checks (checks.tf): the key is read back Enabled and the alias points to the key.
  mock_data "aws_kms_key" {
    defaults = { key_state = "Enabled" }
  }
  mock_data "aws_kms_alias" {
    defaults = { target_key_arn = "arn:aws:kms:us-east-2:000000000000:key/12345678-1234-4234-8234-123456789012" }
  }
  override_resource {
    target = module.kms_key.aws_kms_key.this
    values = { arn = "arn:aws:kms:us-east-2:000000000000:key/12345678-1234-4234-8234-123456789012", key_id = "12345678-1234-4234-8234-123456789012" }
  }
}

variables {
  context                  = "demo"
  region_code              = "useast2"
  env_type                 = "dev"
  protection_profile       = "disposable"
  kms_deletion_window_days = 7
}

run "key_wiring_disposable" {
  command = apply

  assert {
    condition     = module.kms_key.effective_settings.description == "Main CMK of demo (dev)"
    error_message = "K3: description built from the context and the environment type"
  }
  assert {
    condition     = module.kms_key.effective_settings.deletion_window_days == 7 && module.kms_key.effective_settings.rotation == true
    error_message = "K3: window of the input and rotation on"
  }
  assert {
    condition     = module.kms_key.effective_settings.via_services == ["sqs.us-east-2.amazonaws.com", "sns.us-east-2.amazonaws.com", "dynamodb.us-east-2.amazonaws.com"]
    error_message = "K1: usage through the queue, topic and table services"
  }
  assert {
    condition     = jsonencode(module.kms_key.effective_settings.service_producers) == jsonencode(["events.amazonaws.com", "cloudwatch.amazonaws.com"])
    error_message = "K1: producers are the events and alarms services"
  }
  assert {
    condition     = module.kms_key.alias_name == "alias/kms-useast2-demo-dev"
    error_message = "K3: alias by formula"
  }
}

run "key_wiring_strict" {
  command = apply

  variables {
    env_type                 = "prod"
    protection_profile       = "strict"
    kms_deletion_window_days = 30
  }

  assert {
    condition     = module.kms_key.effective_settings.deletion_window_days == 30 && module.kms_key.alias_name == "alias/kms-useast2-demo-prod"
    error_message = "K3: 30 days and the alias of the environment"
  }
}

run "short_window_is_refused_outside_the_disposable_profile" {
  command = plan

  variables {
    protection_profile = "strict"
  }

  expect_failures = [var.kms_deletion_window_days]
}

run "unknown_profile_is_refused" {
  command = plan

  variables {
    protection_profile = "relaxed"
  }

  expect_failures = [var.protection_profile]
}

run "release_requires_the_long_window" {
  command = plan

  variables {
    protection_profile = "release"
  }

  expect_failures = [var.kms_deletion_window_days]
}

run "release_accepts_the_long_window" {
  command = apply

  variables {
    env_type                 = "prod"
    protection_profile       = "release"
    kms_deletion_window_days = 30
  }

  assert {
    condition     = module.kms_key.effective_settings.deletion_window_days == 30
    error_message = "K3: 30 days under the release profile"
  }
}

run "post_apply_check_flags_alias_drift_as_warning" {
  command = plan

  override_data {
    target = data.aws_kms_alias.this
    values = { target_key_arn = "arn:aws:kms:us-east-2:000000000000:key/11111111-1111-1111-1111-111111111111" }
  }

  expect_failures = [check.kms_alias_target]
}
