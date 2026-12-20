# Data unit: the history table. Counterpart of the DataStack nested stack. Attribute and index names are part
# of the contract with the DynamoDB repository of calculator_core: keep them in sync.
locals {
  env_vars = read_terragrunt_config(find_in_parent_folders("env.hcl"))

  mock_commands = get_env("TG_ALLOW_MOCKS", "false") == "true" ? ["validate", "plan", "show"] : ["validate"]
  mock_account  = format("%012d", 0)
}

terraform {
  source = "${get_repo_root()}/aws/terraform//modules/components/data"
}

dependency "security" {
  config_path = "../security"

  mock_outputs_allowed_terraform_commands = local.mock_commands
  mock_outputs = {
    kms_key_arn = format("arn:aws:kms:%s:%s:key/mock-key", local.env_vars.locals.aws_region, local.mock_account)
  }
}

dependency "messaging" {
  config_path = "../messaging"

  mock_outputs_allowed_terraform_commands = local.mock_commands
  mock_outputs = {
    error_topic_arn = format("arn:aws:sns:%s:%s:mock-topic", local.env_vars.locals.aws_region, local.mock_account)
  }
}

inputs = {
  kms_key_arn     = dependency.security.outputs.kms_key_arn
  alarm_topic_arn = dependency.messaging.outputs.error_topic_arn

  table_descriptor = "history"

  # `id` makes each save an idempotent conditional put. The history is read newest first from the
  # `by-occurred-at` index: one constant partition (`record_type`) sorted by "<UTC timestamp>#<id>".
  hash_key = "id"
  attributes = [
    { name = "id", type = "S" },
    { name = "record_type", type = "S" },
    { name = "occurred_at_id", type = "S" },
  ]
  global_secondary_indexes = [
    { name = "by-occurred-at", hash_key = "record_type", range_key = "occurred_at_id" },
  ]

  point_in_time_recovery = local.env_vars.locals.table_point_in_time_recovery
  deletion_protection    = local.env_vars.locals.table_deletion_protection
  contributor_insights   = local.env_vars.locals.table_contributor_insights
}
