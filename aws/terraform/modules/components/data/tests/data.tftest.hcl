# Data component: rows D1 and D2 as wired by the component, and the protection rules of the profile.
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
  # Post-apply check (checks.tf): by default the table is read back protected; a run whose input differs overrides it.
  mock_data "aws_dynamodb_table" {
    defaults = {
      deletion_protection_enabled = true
      point_in_time_recovery      = [{ enabled = true }]
    }
  }
}

variables {
  context            = "demo"
  region_code        = "useast2"
  env_type           = "dev"
  protection_profile = "disposable"
  kms_key_arn        = "arn:aws:kms:us-east-2:000000000000:key/00000000-0000-0000-0000-000000000000"
  alarm_topic_arn    = "arn:aws:sns:us-east-2:000000000000:sns-useast2-demo-internal-errors-dev"
  table_descriptor   = "history"
  hash_key           = "id"
  attributes = [
    { name = "id", type = "S" },
    { name = "record_type", type = "S" },
    { name = "occurred_at_id", type = "S" },
  ]
  global_secondary_indexes = [
    { name = "by-occurred-at", hash_key = "record_type", range_key = "occurred_at_id" },
  ]
  point_in_time_recovery = false
  deletion_protection    = false
  contributor_insights   = false
}

run "disposable_table" {
  command = plan

  override_data {
    target = data.aws_dynamodb_table.this
    values = {
      deletion_protection_enabled = false
      point_in_time_recovery      = [{ enabled = false }]
    }
  }


  assert {
    condition     = output.table_name == "tb-useast2-demo-history-dev" && output.table_arn == "arn:aws:dynamodb:us-east-2:000000000000:table/tb-useast2-demo-history-dev"
    error_message = "D1: name and ARN"
  }
  assert {
    condition     = output.index_arns == { "by-occurred-at" = "arn:aws:dynamodb:us-east-2:000000000000:table/tb-useast2-demo-history-dev/index/by-occurred-at" }
    error_message = "D1: index ARN"
  }
  assert {
    condition     = module.table.effective_settings.billing_mode == "PAY_PER_REQUEST" && module.table.effective_settings.pitr == false && module.table.effective_settings.deletion_protection == false
    error_message = "D1: on-demand, no protections when disposable"
  }
  assert {
    condition     = module.table.effective_settings.contributor_tables == 0 && module.table.effective_settings.contributor_indexes == 0
    error_message = "D1: no Contributor Insights when disposable"
  }
  assert {
    condition     = module.table.effective_settings.alarm_names == sort(["alrm-useast2-demo-history-read-throttles-dev", "alrm-useast2-demo-history-write-throttles-dev", "alrm-useast2-demo-history-by-occurred-at-read-throttles-dev", "alrm-useast2-demo-history-by-occurred-at-write-throttles-dev"])
    error_message = "D2: the four alarms of the template"
  }
}

run "strict_table" {
  command = plan

  variables {
    env_type               = "prod"
    protection_profile     = "strict"
    point_in_time_recovery = true
    deletion_protection    = true
    contributor_insights   = true
  }

  assert {
    condition     = module.table.effective_settings.pitr == true && module.table.effective_settings.deletion_protection == true
    error_message = "D1: point-in-time recovery and deletion protection from the profile"
  }
  assert {
    condition     = module.table.effective_settings.contributor_tables == 1 && module.table.effective_settings.contributor_indexes == 1
    error_message = "D1: Contributor Insights on the table and the index"
  }
}

run "release_lifts_deletion_protection_only" {
  command = plan

  override_data {
    target = data.aws_dynamodb_table.this
    values = {
      deletion_protection_enabled = false
      point_in_time_recovery      = [{ enabled = true }]
    }
  }


  variables {
    env_type               = "prod"
    protection_profile     = "release"
    point_in_time_recovery = true
    deletion_protection    = false
    contributor_insights   = true
  }

  assert {
    condition     = module.table.effective_settings.deletion_protection == false && module.table.effective_settings.pitr == true
    error_message = "the release profile lifts deletion protection and keeps recovery"
  }
}

run "strict_requires_deletion_protection" {
  command = plan

  override_data {
    target = data.aws_dynamodb_table.this
    values = {
      deletion_protection_enabled = false
      point_in_time_recovery      = [{ enabled = true }]
    }
  }

  variables {
    protection_profile     = "strict"
    point_in_time_recovery = true
    deletion_protection    = false
    contributor_insights   = true
  }

  expect_failures = [var.deletion_protection]
}

run "strict_requires_recovery" {
  command = plan

  override_data {
    target = data.aws_dynamodb_table.this
    values = {
      deletion_protection_enabled = true
      point_in_time_recovery      = [{ enabled = false }]
    }
  }

  variables {
    protection_profile     = "strict"
    point_in_time_recovery = false
    deletion_protection    = true
    contributor_insights   = true
  }

  expect_failures = [var.point_in_time_recovery]
}

run "disposable_refuses_deletion_protection" {
  command = plan

  override_data {
    target = data.aws_dynamodb_table.this
    values = {
      deletion_protection_enabled = true
      point_in_time_recovery      = [{ enabled = false }]
    }
  }

  variables {
    deletion_protection = true
  }

  expect_failures = [var.deletion_protection]
}

run "strict_requires_contributor_insights" {
  command = plan

  variables {
    protection_profile     = "strict"
    point_in_time_recovery = true
    deletion_protection    = true
    contributor_insights   = false
  }

  expect_failures = [var.contributor_insights]
}

# The release profile lifts deletion protection and nothing else.
run "release_requires_recovery" {
  command = plan

  override_data {
    target = data.aws_dynamodb_table.this
    values = {
      deletion_protection_enabled = false
      point_in_time_recovery      = [{ enabled = false }]
    }
  }

  variables {
    protection_profile     = "release"
    point_in_time_recovery = false
    deletion_protection    = false
    contributor_insights   = true
  }

  expect_failures = [var.point_in_time_recovery]
}

run "release_requires_contributor_insights" {
  command = plan

  override_data {
    target = data.aws_dynamodb_table.this
    values = {
      deletion_protection_enabled = false
      point_in_time_recovery      = [{ enabled = true }]
    }
  }

  variables {
    protection_profile     = "release"
    point_in_time_recovery = true
    deletion_protection    = false
    contributor_insights   = false
  }

  expect_failures = [var.contributor_insights]
}

run "release_accepts_deletion_protection_on" {
  command = plan

  variables {
    protection_profile     = "release"
    point_in_time_recovery = true
    deletion_protection    = true
    contributor_insights   = true
  }

  assert {
    condition     = module.table.effective_settings.deletion_protection == true
    error_message = "the release profile only allows protection off, it does not force it"
  }
}

run "unknown_profile_is_refused" {
  command = plan

  variables {
    protection_profile = "relaxed"
  }

  expect_failures = [var.protection_profile]
}

run "post_apply_check_flags_drift_as_warning" {
  command = plan

  variables {
    env_type               = "prod"
    protection_profile     = "strict"
    point_in_time_recovery = true
    deletion_protection    = true
    contributor_insights   = true
  }

  override_data {
    target = data.aws_dynamodb_table.this
    values = {
      deletion_protection_enabled = false
      point_in_time_recovery      = [{ enabled = true }]
    }
  }

  expect_failures = [check.table_protection]
}
