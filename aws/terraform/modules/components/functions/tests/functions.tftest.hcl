# Functions component: rows L1, F1, F2, F4-F6, R1, R2, G1 as wired by the component (the resources are tested in the
# blocks). The digest fixture below was produced by aws/scripts/cfn_build.compute_digest for the eight inputs of the
# variables block; test_tf_digest_fixture.py keeps it equal to that function.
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
  # Post-apply check (checks.tf): the functions are read back with the tracing of the strict profile.
  mock_data "aws_lambda_function" {
    defaults = { tracing_config = [{ mode = "Active" }] }
  }
  mock_data "aws_iam_policy" {
    defaults = { arn = "arn:aws:iam::000000000000:policy/iamp-useast2-baseline-boundary-org" }
  }
}

variables {
  context                   = "demo"
  region_code               = "useast2"
  env_type                  = "dev"
  protection_profile        = "strict"
  permissions_boundary_name = "iamp-useast2-baseline-boundary-org"
  alarm_topic_arn           = "arn:aws:sns:us-east-2:000000000000:sns-useast2-demo-internal-errors-dev"
  enable_xray               = true
  log_retention_days        = 90
  cors_allow_origin         = "https://app.example.com"
  cognito_user_pool_id      = "us-east-2_Example1"
  cognito_app_client_id     = "exampleclient0123"
  artifact_bucket           = "example-artifacts"
  layer_artifact            = { key = "example/dev/terraform/layer-base-0123456789abcdef.zip", sha256_b64 = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=" }
  layer_description         = "Pinned common dependencies"

  common_environment = {
    EVENT_PUBLISHER = "eventbridge"
    EVENT_BUS_NAME  = "evb-useast2-demo-dev"
    ERROR_NOTIFIER  = "eventbridge"
  }

  functions = {
    "calc-add" = {
      timeout_s   = 5
      environment = { SERVICE_NAME = "calc-add", POWERTOOLS_SERVICE_NAME = "calc-add" }
      artifact    = { key = "example/dev/terraform/calc-add-0123456789abcdef.zip", sha256_b64 = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=" }
      statements  = [{ sid = "PublishEvents", actions = ["events:PutEvents"], resources = ["arn:aws:events:us-east-2:000000000000:event-bus/evb-useast2-demo-dev"] }]
    }
    "calc-sub" = {
      timeout_s   = 5
      environment = { SERVICE_NAME = "calc-sub", POWERTOOLS_SERVICE_NAME = "calc-sub" }
      artifact    = { key = "example/dev/terraform/calc-sub-0123456789abcdef.zip", sha256_b64 = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=" }
      statements  = [{ sid = "PublishEvents", actions = ["events:PutEvents"], resources = ["arn:aws:events:us-east-2:000000000000:event-bus/evb-useast2-demo-dev"] }]
    }
    "calc-mul" = {
      timeout_s   = 5
      environment = { SERVICE_NAME = "calc-mul", POWERTOOLS_SERVICE_NAME = "calc-mul" }
      artifact    = { key = "example/dev/terraform/calc-mul-0123456789abcdef.zip", sha256_b64 = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=" }
      statements  = [{ sid = "PublishEvents", actions = ["events:PutEvents"], resources = ["arn:aws:events:us-east-2:000000000000:event-bus/evb-useast2-demo-dev"] }]
    }
    "calc-div" = {
      timeout_s   = 5
      environment = { SERVICE_NAME = "calc-div", POWERTOOLS_SERVICE_NAME = "calc-div" }
      artifact    = { key = "example/dev/terraform/calc-div-0123456789abcdef.zip", sha256_b64 = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=" }
      statements  = [{ sid = "PublishEvents", actions = ["events:PutEvents"], resources = ["arn:aws:events:us-east-2:000000000000:event-bus/evb-useast2-demo-dev"] }]
    }
    "history-writer" = {
      timeout_s = 10
      environment = {
        SERVICE_NAME            = "history-writer"
        POWERTOOLS_SERVICE_NAME = "history-writer"
        REPOSITORY_BACKEND      = "dynamodb"
        HISTORY_TABLE_NAME      = "tb-useast2-demo-history-dev"
      }
      artifact = { key = "example/dev/terraform/history-writer-0123456789abcdef.zip", sha256_b64 = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=" }
      sqs_source = {
        queue_arn                 = "arn:aws:sqs:us-east-2:000000000000:sqs-useast2-demo-history-dev"
        batch_size                = 10
        maximum_concurrency       = 5
        maximum_batching_window_s = 0
      }
      statements = [
        { sid = "PublishEvents", actions = ["events:PutEvents"], resources = ["arn:aws:events:us-east-2:000000000000:event-bus/evb-useast2-demo-dev"] },
        { sid = "ConsumeHistoryQueue", actions = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"], resources = ["arn:aws:sqs:us-east-2:000000000000:sqs-useast2-demo-history-dev"] },
        { sid = "WriteHistoryTable", actions = ["dynamodb:PutItem"], resources = ["arn:aws:dynamodb:us-east-2:000000000000:table/tb-useast2-demo-history-dev"] },
        {
          sid       = "DecryptQueueAndTable"
          actions   = ["kms:Decrypt", "kms:GenerateDataKey"]
          resources = ["arn:aws:kms:us-east-2:000000000000:key/00000000-0000-0000-0000-000000000000"]
          condition = { StringEquals = { "kms:ViaService" = ["sqs.us-east-2.amazonaws.com", "dynamodb.us-east-2.amazonaws.com"] } }
        },
      ]
    }
    "history-reader" = {
      timeout_s = 10
      environment = {
        SERVICE_NAME            = "history-reader"
        POWERTOOLS_SERVICE_NAME = "history-reader"
        REPOSITORY_BACKEND      = "dynamodb"
        HISTORY_TABLE_NAME      = "tb-useast2-demo-history-dev"
      }
      artifact = { key = "example/dev/terraform/history-reader-0123456789abcdef.zip", sha256_b64 = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=" }
      statements = [
        { sid = "PublishEvents", actions = ["events:PutEvents"], resources = ["arn:aws:events:us-east-2:000000000000:event-bus/evb-useast2-demo-dev"] },
        { sid = "QueryHistoryTable", actions = ["dynamodb:Query"], resources = ["arn:aws:dynamodb:us-east-2:000000000000:table/tb-useast2-demo-history-dev", "arn:aws:dynamodb:us-east-2:000000000000:table/tb-useast2-demo-history-dev/index/by-occurred-at"] },
        {
          sid       = "DecryptTable"
          actions   = ["kms:Decrypt"]
          resources = ["arn:aws:kms:us-east-2:000000000000:key/00000000-0000-0000-0000-000000000000"]
          condition = { StringEquals = { "kms:ViaService" = ["dynamodb.us-east-2.amazonaws.com"] } }
        },
      ]
    }
  }
}

run "layer" {
  command = plan

  assert {
    condition     = module.layer.effective_settings.layer_name == "lyr-useast2-demo-base-dev" && module.layer.effective_settings.description == "Pinned common dependencies" && module.layer.effective_settings.skip_destroy == true
    error_message = "L1: name, description of the template, retained"
  }
  assert {
    condition     = module.layer.effective_settings.runtimes == tolist(["python3.14"]) && module.layer.effective_settings.architectures == tolist(["arm64"])
    error_message = "L1: python3.14 on arm64"
  }
  assert {
    condition     = module.layer.effective_settings.s3_bucket == "example-artifacts" && module.layer.effective_settings.s3_key == var.layer_artifact.key && module.layer.effective_settings.source_code_hash == var.layer_artifact.sha256_b64
    error_message = "L1: code from the stored object, hash from the manifest"
  }
}

run "six_functions_with_roles_and_alarms" {
  command = plan

  assert {
    condition     = sort(keys(output.effective_settings.functions)) == tolist(["calc-add", "calc-div", "calc-mul", "calc-sub", "history-reader", "history-writer"])
    error_message = "six functions"
  }
  assert {
    condition     = length([for f in output.effective_settings.functions : f.role_name]) == 6 && alltrue([for f in output.effective_settings.functions : f.role_inline_policies == 1])
    error_message = "R1/R2: six roles, one inline policy each"
  }
  assert {
    condition     = alltrue([for k, f in output.effective_settings.functions : f.role_name == "iamr-useast2-demo-${k}-dev" && f.policy_name == "iamp-useast2-demo-${k}-dev" && f.role_description == "Execution role of the ${k} function (dev)" && f.role_session_seconds == 3600])
    error_message = "R1: role and policy names, description and session of the template"
  }
  assert {
    condition     = alltrue([for f in output.effective_settings.functions : f.role_boundary == f.boundary_policy_arn])
    error_message = "R1: every role carries the boundary read from the policy"
  }
  assert {
    condition     = sum([for f in output.effective_settings.functions : length(f.alarms)]) == 12
    error_message = "F6: twelve Lambda alarms"
  }
  assert {
    condition     = alltrue([for k, f in output.effective_settings.functions : f.alarms["errors"].description == "Errors on the live alias of ${k}" && f.alarms["throttles"].description == "Throttles on the live alias of ${k}"])
    error_message = "F6: alarm descriptions of the template"
  }
  assert {
    condition     = alltrue([for k, f in output.effective_settings.functions : f.memory_size == 256 && f.runtime == "python3.14" && f.architectures == tolist(["arm64"]) && f.handler == "handler.handler" && f.description == null && f.kms_key_arn == null && f.layer_count == 1])
    error_message = "F1: 256 MB, python3.14, arm64, handler.handler, no description, one layer, no environment key"
  }
  assert {
    condition     = alltrue([for k, f in output.effective_settings.functions : f.timeout == (startswith(k, "calc-") ? 5 : 10)])
    error_message = "F1: timeout 5 for calculators, 10 for history"
  }
  assert {
    condition     = alltrue([for f in output.effective_settings.functions : f.tracing_mode == "Active" && f.log_format == "JSON" && f.log_group_kms_key_id == null && f.log_group_retention == 90 && f.alias_name == "live" && f.alias_description == null])
    error_message = "F1/F4/G1: tracing Active, JSON logs, no CMK, retention 90, alias live without description"
  }
}

run "tracing_off_in_the_disposable_profile" {
  command = plan

  override_data {
    target = data.aws_lambda_function.sample
    values = { tracing_config = [{ mode = "PassThrough" }] }
  }

  variables {
    protection_profile = "disposable"
    enable_xray        = false
    log_retention_days = 14
  }

  assert {
    condition     = alltrue([for f in output.effective_settings.functions : f.tracing_mode == "PassThrough" && f.log_group_retention == 14 && f.environment.POWERTOOLS_TRACE_DISABLED == "true"])
    error_message = "tracing PassThrough, retention 14 and POWERTOOLS_TRACE_DISABLED true when tracing is off"
  }
  assert {
    condition     = alltrue([for f in output.effective_settings.functions : !contains([for s in f.policy_document.Statement : s.Sid], "WriteTraces")])
    error_message = "R2: no WriteTraces without tracing"
  }
}

run "environment_per_function" {
  command = plan

  assert {
    condition = alltrue([for k, f in output.effective_settings.functions : toset(keys(f.environment)) == toset(concat(
      ["ENVIRONMENT", "CORS_ALLOW_ORIGIN", "COGNITO_APP_CLIENT_ID", "EVENT_PUBLISHER", "EVENT_BUS_NAME", "ERROR_NOTIFIER", "POWERTOOLS_TRACE_DISABLED", "CONFIG_DIGEST", "SERVICE_NAME", "POWERTOOLS_SERVICE_NAME"],
    startswith(k, "history-") ? ["REPOSITORY_BACKEND", "HISTORY_TABLE_NAME"] : []))])
    error_message = "F2: the keys of the template for every function; history functions add the repository keys"
  }
  assert {
    condition = alltrue([for k, f in output.effective_settings.functions : f.environment.EVENT_PUBLISHER == "eventbridge" && f.environment.ERROR_NOTIFIER == "eventbridge" && f.environment.EVENT_BUS_NAME == "evb-useast2-demo-dev" && f.environment.ENVIRONMENT == "dev" &&
    f.environment.COGNITO_APP_CLIENT_ID == "exampleclient0123" && f.environment.CORS_ALLOW_ORIGIN == "https://app.example.com" && f.environment.POWERTOOLS_TRACE_DISABLED == "false" && f.environment.SERVICE_NAME == k && f.environment.POWERTOOLS_SERVICE_NAME == k])
    error_message = "F2: values of the template (eventbridge publisher and notifier, no SNS variables)"
  }
  assert {
    condition     = alltrue([for k, f in output.effective_settings.functions : !contains(keys(f.environment), "ERROR_TOPIC_ARN") && (startswith(k, "history-") ? f.environment.REPOSITORY_BACKEND == "dynamodb" && f.environment.HISTORY_TABLE_NAME == "tb-useast2-demo-history-dev" : true)])
    error_message = "F2: history functions use the dynamodb repository and have no topic variable"
  }
}

run "policies_per_function" {
  command = plan

  assert {
    condition     = [for s in output.effective_settings.functions["calc-add"].policy_document.Statement : s.Sid] == ["WriteOwnLogs", "WriteTraces", "PublishEvents"]
    error_message = "R2: calculators have own logs, traces and PublishEvents"
  }
  assert {
    condition     = [for s in output.effective_settings.functions["history-writer"].policy_document.Statement : s.Sid] == ["WriteOwnLogs", "WriteTraces", "PublishEvents", "ConsumeHistoryQueue", "WriteHistoryTable", "DecryptQueueAndTable"]
    error_message = "R2: writer statements and Sids of the template"
  }
  assert {
    condition     = [for s in output.effective_settings.functions["history-reader"].policy_document.Statement : s.Sid] == ["WriteOwnLogs", "WriteTraces", "PublishEvents", "QueryHistoryTable", "DecryptTable"]
    error_message = "R2: reader statements and Sids of the template"
  }
  assert {
    condition     = output.effective_settings.functions["history-writer"].policy_document.Statement[4].Action == "dynamodb:PutItem" && output.effective_settings.functions["history-writer"].policy_document.Statement[4].Resource == "arn:aws:dynamodb:us-east-2:000000000000:table/tb-useast2-demo-history-dev"
    error_message = "R2: PutItem on the table only"
  }
}

run "queue_mapping_only_on_the_writer" {
  command = plan

  assert {
    condition     = output.effective_settings.functions["history-writer"].mapping == { batch_size = 10, batching_window = 0, response_types = toset(["ReportBatchItemFailures"]), maximum_concurrency = 5 }
    error_message = "F5: batch 10, window 0, ReportBatchItemFailures, concurrency 5"
  }
  assert {
    condition     = alltrue([for k, f in output.effective_settings.functions : k == "history-writer" || f.mapping == null])
    error_message = "F5: no mapping on the other functions"
  }
}

# Row F2 / design 3.5: the Terraform expression gives the value that cfn_build.compute_digest gives for the same inputs.
run "digest_equals_the_build_script" {
  command = plan

  assert {
    condition     = output.config_digest == "fbca5dcfc1"
    error_message = "CONFIG_DIGEST differs from cfn_build.compute_digest for the same eight inputs"
  }
  assert {
    condition     = alltrue([for f in output.effective_settings.functions : f.environment.CONFIG_DIGEST == "fbca5dcfc1"])
    error_message = "every function carries the digest"
  }
}

run "digest_changes_with_cors_origin" {
  command = plan

  variables {
    cors_allow_origin = "https://other.example.com"
  }

  assert {
    condition     = output.config_digest != "fbca5dcfc1"
    error_message = "a changed CorsAllowOrigin must change the digest"
  }
}

run "digest_changes_with_tracing" {
  command = plan

  override_data {
    target = data.aws_lambda_function.sample
    values = { tracing_config = [{ mode = "PassThrough" }] }
  }

  variables {
    protection_profile = "disposable"
    enable_xray        = false
  }

  assert {
    condition     = output.config_digest != "fbca5dcfc1"
    error_message = "a changed EnableXRay must change the digest"
  }
}

run "digest_changes_with_boundary" {
  command = plan

  variables {
    permissions_boundary_name = "iamp-uswest2-baseline-boundary-org"
  }

  assert {
    condition     = output.config_digest != "fbca5dcfc1"
    error_message = "a changed PermissionsBoundaryName must change the digest"
  }
}

run "digest_changes_with_cognito_ids" {
  command = plan

  variables {
    cognito_user_pool_id = "us-east-2_Example2"
  }

  assert {
    condition     = output.config_digest != "fbca5dcfc1"
    error_message = "a changed CognitoUserPoolId must change the digest"
  }
}

run "digest_changes_with_app_client" {
  command = plan

  variables {
    cognito_app_client_id = "exampleclient9999"
  }

  assert {
    condition     = output.config_digest != "fbca5dcfc1"
    error_message = "a changed CognitoAppClientId must change the digest"
  }
}

run "digest_changes_with_naming" {
  command = plan

  variables {
    context = "other"
  }

  assert {
    condition     = output.config_digest != "fbca5dcfc1"
    error_message = "a changed Context must change the digest"
  }
}

run "digest_changes_with_environment" {
  command = plan

  variables {
    env_type = "prod"
  }

  assert {
    condition     = output.config_digest != "fbca5dcfc1"
    error_message = "a changed EnvironmentType must change the digest"
  }
}

run "digest_changes_with_region" {
  command = plan

  variables {
    region_code = "uswest2"
  }

  assert {
    condition     = output.config_digest != "fbca5dcfc1"
    error_message = "a changed StrippedRegion must change the digest"
  }
}

run "strict_requires_tracing" {
  command = plan

  override_data {
    target = data.aws_lambda_function.sample
    values = { tracing_config = [{ mode = "PassThrough" }] }
  }

  variables {
    protection_profile = "strict"
    enable_xray        = false
  }

  expect_failures = [var.enable_xray]
}

run "strict_requires_90_days_of_logs" {
  command = plan

  variables {
    protection_profile = "strict"
    log_retention_days = 30
  }

  expect_failures = [var.log_retention_days]
}

run "strict_rejects_wildcard_origin" {
  command = plan

  variables {
    protection_profile = "strict"
    cors_allow_origin  = "*"
  }

  expect_failures = [var.cors_allow_origin]
}

run "release_requires_tracing" {
  command = plan

  variables {
    protection_profile = "release"
    enable_xray        = false
  }

  expect_failures = [var.enable_xray]
}

run "release_requires_90_days_of_logs" {
  command = plan

  variables {
    protection_profile = "release"
    log_retention_days = 30
  }

  expect_failures = [var.log_retention_days]
}

run "release_rejects_wildcard_origin" {
  command = plan

  variables {
    protection_profile = "release"
    cors_allow_origin  = "*"
  }

  expect_failures = [var.cors_allow_origin]
}

run "release_keeps_the_strict_settings_valid" {
  command = plan

  variables {
    protection_profile = "release"
  }

  assert {
    condition     = length(output.effective_settings.functions) == 6
    error_message = "the release profile accepts the strict settings"
  }
}

run "unknown_profile_is_refused" {
  command = plan

  variables {
    protection_profile = "relaxed"
  }

  expect_failures = [var.protection_profile]
}

# R1: the component refuses a boundary name that is not the baseline pattern.
run "boundary_name_must_be_the_baseline_pattern" {
  command = plan

  variables {
    permissions_boundary_name = "iamp-useast2-custom"
  }

  expect_failures = [var.permissions_boundary_name]
}

# F2: the app client id is part of the digest and of every environment; a value with punctuation is refused.
run "app_client_id_with_punctuation_is_rejected" {
  command = plan

  variables {
    cognito_app_client_id = "client id!"
  }

  expect_failures = [var.cognito_app_client_id]
}
