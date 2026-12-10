locals {
  env_vars = read_terragrunt_config(find_in_parent_folders("env.hcl"))
}

terraform {
  source = "${get_repo_root()}/aws/terraform/modules/messaging"
}

dependency "security" {
  config_path = "../security"

  mock_outputs = {
    kms_key_arn = "arn:aws:kms:us-east-1:111122223333:key/mock-kms-key"
  }
}

inputs = {
  alert_email = local.env_vars.locals.alert_email
  kms_key_arn = dependency.security.outputs.kms_key_arn

  archive_retention_days = local.env_vars.locals.event_archive_retention_days
}
