# History table (DynamoDB). Its only consumers are history-writer (PutItem) and
# history-reader (Query on the index). Attribute and index names are part of the
# contract with DynamoDbCalculationRepository (calculator_core): keep them in sync.
locals {
  env_vars = read_terragrunt_config(find_in_parent_folders("env.hcl"))
}

terraform {
  source = "${get_repo_root()}/aws/terraform/modules/dynamodb-table"
}

dependency "security" {
  config_path = "../security"
  mock_outputs = {
    kms_key_arn = "arn:aws:kms:us-east-1:111122223333:key/mock-kms-key"
  }
}

dependency "messaging" {
  config_path = "../messaging"
  mock_outputs = {
    error_topic_arn = "arn:aws:sns:us-east-1:111122223333:mock-topic"
  }
}

inputs = {
  descriptor = "history"

  # `id` makes each save an idempotent conditional put. The history is read newest
  # first from the `by-occurred-at` index: one constant partition (`record_type`)
  # sorted by "<UTC timestamp>#<id>".
  hash_key = "id"
  attributes = [
    { name = "id", type = "S" },
    { name = "record_type", type = "S" },
    { name = "occurred_at_id", type = "S" },
  ]
  global_secondary_indexes = [
    { name = "by-occurred-at", hash_key = "record_type", range_key = "occurred_at_id" },
  ]

  kms_key_arn     = dependency.security.outputs.kms_key_arn
  alarm_topic_arn = dependency.messaging.outputs.error_topic_arn

  point_in_time_recovery       = local.env_vars.locals.table_point_in_time_recovery
  deletion_protection          = local.env_vars.locals.table_deletion_protection
  backup_enabled               = local.env_vars.locals.table_backup_enabled
  backup_retention_days        = local.env_vars.locals.table_backup_retention_days
  contributor_insights_enabled = local.env_vars.locals.table_contributor_insights
}
