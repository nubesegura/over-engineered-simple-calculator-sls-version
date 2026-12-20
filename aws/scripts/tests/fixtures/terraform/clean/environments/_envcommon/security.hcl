locals {
  env_vars = read_terragrunt_config(find_in_parent_folders("env.hcl"))
}

dependency "kms" {
  config_path = "../kms"

  mock_outputs = {
    key_arn = "arn:aws:kms:us-east-2:123456789012:key/mock-key"
  }
}

inputs = {
  kms_key_arn = dependency.kms.outputs.key_arn
}
