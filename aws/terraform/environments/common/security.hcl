locals {
  env_vars = read_terragrunt_config(find_in_parent_folders("env.hcl"))
}

terraform {
  source = "${get_repo_root()}/aws/terraform/modules/security"
}

inputs = {
  deletion_window_in_days = local.env_vars.locals.kms_deletion_window_days
}
