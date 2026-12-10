include "root" {
  path = find_in_parent_folders("root.hcl")
}

locals {
  env_vars = read_terragrunt_config(find_in_parent_folders("env.hcl"))
}

# Reads/writes the DynamoDB history table.
include "envcommon" {
  path = "${dirname(find_in_parent_folders("root.hcl"))}/common/lambda-service-data.hcl"
}

inputs = {
  # Only the API-facing history-reader checks the ID token audience; history-writer (SQS)
  # shares lambda-service-data.hcl and does not get it.
  extra_environment_variables = {
    COGNITO_APP_CLIENT_ID = local.env_vars.locals.cognito_app_client_id
  }
}
