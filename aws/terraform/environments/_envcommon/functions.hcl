# Functions unit: dependencies layer and the six functions. Counterpart of the functions part of the AppStack
# nested stack. Packages are built and uploaded outside Terraform; the manifest of that step names them.
locals {
  env_vars = read_terragrunt_config(find_in_parent_folders("env.hcl"))
  env      = local.env_vars.locals.env
  region   = local.env_vars.locals.aws_region
  # Same formula as root.hcl.
  region_code = replace(local.region, "-", "")

  mock_commands = get_env("TG_ALLOW_MOCKS", "false") == "true" ? ["validate", "plan", "show"] : ["validate"]
  mock_account  = format("%012d", 0)

  # Artifact manifest written by the packaging step: { env, artifacts = { <name> = { bucket, key, object_sha256 } } };
  # one bucket for all of them. A destroy needs no package: TG_DESTROY=true lets the units read placeholders, but only
  # for the commands where that is safe: `plan -destroy`, `apply <saved plan file>` (a saved plan ignores new inputs)
  # and the read-only ones below. A bare `destroy`, an `apply` without a plan file and a plan that is not a destroy
  # plan stop with an error before any work (the design destroys only through saved plans), and any other run
  # without the manifest fails when the file is read, so a plan or an apply can never see a placeholder. The mock
  # validate (offline checks) reads them too.
  terraform_command   = get_terraform_command()
  destroy_requested   = get_env("TG_DESTROY", "false") == "true"
  cli_positional      = [for a in get_terraform_cli_args() : a if !startswith(a, "-") && a != local.terraform_command]
  is_destroy_command  = (local.terraform_command == "plan" && contains(get_terraform_cli_args(), "-destroy")) || (local.terraform_command == "apply" && length(local.cli_positional) > 0)
  is_readonly_command = contains(["init", "output", "show", "validate"], local.terraform_command)
  is_mock_validate    = get_env("TG_ALLOW_MOCKS", "false") == "true" && local.terraform_command == "validate"
  destroy_checked = (
    !local.destroy_requested || local.is_destroy_command || local.is_readonly_command ? "ok" :
    tonumber("TG_DESTROY refused: placeholder packages are only for plan -destroy and apply of a saved plan file (this run is '${local.terraform_command}')")
  )
  placeholder_mode = local.destroy_checked == "ok" && ((local.destroy_requested && (local.is_destroy_command || local.is_readonly_command)) || local.is_mock_validate)
  placeholder_hash = format("%s=", join("", [for i in range(43) : "A"]))
  names            = ["layer-base", "calc-add", "calc-sub", "calc-mul", "calc-div", "history-writer", "history-reader"]

  # One shape for both sources (JSON text), so everything after this line is the same code for a manifest and for
  # placeholders.
  manifest = jsondecode(local.placeholder_mode ? jsonencode({
    env = local.env
    artifacts = {
      for n in local.names : n => { bucket = "placeholder-artifacts", key = "placeholder/${n}.zip", object_sha256 = local.placeholder_hash }
    }
  }) : file("${get_repo_root()}/aws/.build/terraform/artifacts-${local.env}.json"))

  # The manifest must be the one of this environment and hold exactly the seven expected packages.
  manifest_names = keys(try(local.manifest.artifacts, {}))
  missing_names  = [for n in local.names : n if !contains(local.manifest_names, n)]
  extra_names    = [for n in local.manifest_names : n if !contains(local.names, n)]
  manifest_checked = (
    try(local.manifest.env, "") != local.env ?
    tonumber("manifest env '${try(local.manifest.env, "")}' is not '${local.env}': rebuild the packages for this environment with tf_package.py") :
    length(local.missing_names) > 0 || length(local.extra_names) > 0 ?
    tonumber("manifest artifacts do not match the expected seven (missing: ${join(", ", local.missing_names)}; unexpected: ${join(", ", local.extra_names)})") :
    "ok"
  )
  manifest_artifacts = local.manifest_checked == "ok" ? {
    for n, a in local.manifest.artifacts : n => { bucket = a.bucket, key = a.key, object_sha256 = a.object_sha256 }
  } : {}

  artifact = { for n in local.names : n => { key = local.manifest_artifacts[n].key, sha256_b64 = local.manifest_artifacts[n].object_sha256 } }

  cors_allow_origin = local.env_vars.locals.cors_allow_origin
  enable_xray       = local.env_vars.locals.enable_xray

  # kms:ViaService values for the services that read encrypted data.
  via_sqs      = "sqs.${local.region}.amazonaws.com"
  via_dynamodb = "dynamodb.${local.region}.amazonaws.com"
}

terraform {
  source = "${get_repo_root()}/aws/terraform//modules/components/functions"
}

dependency "security" {
  config_path = "../../platform/security"

  mock_outputs_allowed_terraform_commands = local.mock_commands
  mock_outputs = {
    kms_key_arn = format("arn:aws:kms:%s:%s:key/mock-key", local.env_vars.locals.aws_region, local.mock_account)
  }
}

dependency "messaging" {
  config_path = "../../platform/messaging"

  mock_outputs_allowed_terraform_commands = local.mock_commands
  mock_outputs = {
    error_topic_arn   = format("arn:aws:sns:%s:%s:mock-topic", local.env_vars.locals.aws_region, local.mock_account)
    event_bus_name    = "mock-bus"
    event_bus_arn     = format("arn:aws:events:%s:%s:event-bus/mock-bus", local.env_vars.locals.aws_region, local.mock_account)
    history_queue_arn = format("arn:aws:sqs:%s:%s:mock-queue", local.env_vars.locals.aws_region, local.mock_account)
  }
}

dependency "data" {
  config_path = "../../platform/data"

  mock_outputs_allowed_terraform_commands = local.mock_commands
  mock_outputs = {
    table_name = "mock-table"
    table_arn  = format("arn:aws:dynamodb:%s:%s:table/mock-table", local.env_vars.locals.aws_region, local.mock_account)
    index_arns = { "by-occurred-at" = format("arn:aws:dynamodb:%s:%s:table/mock-table/index/by-occurred-at", local.env_vars.locals.aws_region, local.mock_account) }
  }
}

inputs = {
  permissions_boundary_name = local.env_vars.locals.permissions_boundary_name
  alarm_topic_arn           = dependency.messaging.outputs.error_topic_arn
  enable_xray               = local.enable_xray
  log_retention_days        = local.env_vars.locals.log_retention_days
  cors_allow_origin         = local.cors_allow_origin

  # Shape the CONFIG_DIGEST computed by the component (same eight inputs as the CloudFormation build step).
  cognito_user_pool_id  = local.env_vars.locals.cognito_user_pool_id
  cognito_app_client_id = local.env_vars.locals.cognito_app_client_id

  artifact_bucket   = local.manifest_artifacts["layer-base"].bucket
  layer_artifact    = local.artifact["layer-base"]
  layer_description = "Pinned common dependencies"

  # ENVIRONMENT, CORS_ALLOW_ORIGIN, COGNITO_APP_CLIENT_ID, POWERTOOLS_TRACE_DISABLED and CONFIG_DIGEST are added
  # by the component from its own inputs.
  common_environment = {
    EVENT_PUBLISHER = "eventbridge"
    EVENT_BUS_NAME  = dependency.messaging.outputs.event_bus_name
    ERROR_NOTIFIER  = "eventbridge"
  }

  # Statements of each role, one per CloudFormation statement (the own-log and trace statements are added by the
  # function block). Sids are the CloudFormation ones.
  functions = {
    "calc-add" = {
      timeout_s   = 5
      environment = { SERVICE_NAME = "calc-add", POWERTOOLS_SERVICE_NAME = "calc-add" }
      artifact    = local.artifact["calc-add"]
      statements = [
        { sid = "PublishEvents", actions = ["events:PutEvents"], resources = [dependency.messaging.outputs.event_bus_arn] },
      ]
    }
    "calc-sub" = {
      timeout_s   = 5
      environment = { SERVICE_NAME = "calc-sub", POWERTOOLS_SERVICE_NAME = "calc-sub" }
      artifact    = local.artifact["calc-sub"]
      statements = [
        { sid = "PublishEvents", actions = ["events:PutEvents"], resources = [dependency.messaging.outputs.event_bus_arn] },
      ]
    }
    "calc-mul" = {
      timeout_s   = 5
      environment = { SERVICE_NAME = "calc-mul", POWERTOOLS_SERVICE_NAME = "calc-mul" }
      artifact    = local.artifact["calc-mul"]
      statements = [
        { sid = "PublishEvents", actions = ["events:PutEvents"], resources = [dependency.messaging.outputs.event_bus_arn] },
      ]
    }
    "calc-div" = {
      timeout_s   = 5
      environment = { SERVICE_NAME = "calc-div", POWERTOOLS_SERVICE_NAME = "calc-div" }
      artifact    = local.artifact["calc-div"]
      statements = [
        { sid = "PublishEvents", actions = ["events:PutEvents"], resources = [dependency.messaging.outputs.event_bus_arn] },
      ]
    }
    "history-writer" = {
      timeout_s = 10
      environment = {
        SERVICE_NAME            = "history-writer"
        POWERTOOLS_SERVICE_NAME = "history-writer"
        REPOSITORY_BACKEND      = "dynamodb"
        HISTORY_TABLE_NAME      = dependency.data.outputs.table_name
      }
      artifact = local.artifact["history-writer"]
      sqs_source = {
        queue_arn                 = dependency.messaging.outputs.history_queue_arn
        batch_size                = 10
        maximum_concurrency       = 5
        maximum_batching_window_s = 0
      }
      statements = [
        { sid = "PublishEvents", actions = ["events:PutEvents"], resources = [dependency.messaging.outputs.event_bus_arn] },
        { sid = "ConsumeHistoryQueue", actions = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"], resources = [dependency.messaging.outputs.history_queue_arn] },
        { sid = "WriteHistoryTable", actions = ["dynamodb:PutItem"], resources = [dependency.data.outputs.table_arn] },
        {
          sid       = "DecryptQueueAndTable"
          actions   = ["kms:Decrypt", "kms:GenerateDataKey"]
          resources = [dependency.security.outputs.kms_key_arn]
          condition = { StringEquals = { "kms:ViaService" = [local.via_sqs, local.via_dynamodb] } }
        },
      ]
    }
    "history-reader" = {
      timeout_s = 10
      environment = {
        SERVICE_NAME            = "history-reader"
        POWERTOOLS_SERVICE_NAME = "history-reader"
        REPOSITORY_BACKEND      = "dynamodb"
        HISTORY_TABLE_NAME      = dependency.data.outputs.table_name
      }
      artifact = local.artifact["history-reader"]
      statements = [
        { sid = "PublishEvents", actions = ["events:PutEvents"], resources = [dependency.messaging.outputs.event_bus_arn] },
        { sid = "QueryHistoryTable", actions = ["dynamodb:Query"], resources = concat([dependency.data.outputs.table_arn], values(dependency.data.outputs.index_arns)) },
        {
          sid       = "DecryptTable"
          actions   = ["kms:Decrypt"]
          resources = [dependency.security.outputs.kms_key_arn]
          condition = { StringEquals = { "kms:ViaService" = [local.via_dynamodb] } }
        },
      ]
    }
  }
}
