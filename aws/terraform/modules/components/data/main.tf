module "table" {
  source = "git::https://github.com/nubesegura/nubesegura-terraform-modules.git//blocks/aws/dynamodb-table?ref=v1.0.0"

  context     = var.context
  region_code = var.region_code
  env_type    = var.env_type

  descriptor               = var.table_descriptor
  hash_key                 = var.hash_key
  attributes               = var.attributes
  global_secondary_indexes = var.global_secondary_indexes
  kms_key_arn              = var.kms_key_arn
  point_in_time_recovery   = var.point_in_time_recovery
  deletion_protection      = var.deletion_protection
  contributor_insights     = var.contributor_insights
  alarm_topic_arn          = var.alarm_topic_arn
}
