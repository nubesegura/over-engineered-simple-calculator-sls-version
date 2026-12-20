locals {
  # Read environment variables
  env_vars = read_terragrunt_config(find_in_parent_folders("env.hcl"))
  env      = local.env_vars.locals.env

  # Read regional variables if present, fallback to env.hcl
  region_vars = read_terragrunt_config(find_in_parent_folders("region.hcl", find_in_parent_folders("env.hcl")))
  region      = try(local.region_vars.locals.aws_region, local.env_vars.locals.aws_region)

  # Naming convention: <acronym>-<region>-<context>[-<descriptor>]-<env-type>.
  # `context` is the same in every environment, so it lives here and not in env.hcl.
  context     = read_terragrunt_config("${get_parent_terragrunt_dir()}/naming.hcl").locals.context
  region_code = replace(local.region, "-", "")

  # Protection profile (fail-safe): disposable only for the exact environment dev, strict for any other value.
  # Modules receive the profile and never an environment name.
  base_profile = local.env == "dev" ? "disposable" : "strict"

  # The only override is TG_PROTECTION_OVERRIDE=destroy-prod, which gives the release profile and only where the
  # profile would be strict. Any other value, or the override on dev, stops the run (the message is the error).
  profile_override = get_env("TG_PROTECTION_OVERRIDE", "")
  protection_profile = (
    local.profile_override == "" ? local.base_profile : (
      local.profile_override == "destroy-prod" && local.base_profile == "strict" ? "release" :
      tonumber("TG_PROTECTION_OVERRIDE refused: only destroy-prod is accepted, and never on the disposable profile")
    )
  )

  # State bucket and account come from the environment with no default. An empty bucket stops the run.
  state_bucket = get_env("TG_STATE_BUCKET")
  checked_state_bucket = (
    local.state_bucket != "" ? local.state_bucket :
    tonumber("owner action: account baseline (the state bucket name TG_STATE_BUCKET is empty)")
  )
  account_id = get_env("AWS_ACCOUNT_ID")

  # Mandatory business tags (team standard). The CI checks that repo-name matches the
  # GitHub repository name.
  mandatory_tags = {
    "team-owner"   = "nube-segura"
    "project-name" = "over-engineered-calculator"
    "app-name"     = "calc-api"
    "repo-name"    = "over-engineered-simple-calculator-sls-version"
    "env-type"     = local.env
  }
}

generate "provider" {
  path      = "provider.tf"
  if_exists = "overwrite_terragrunt"
  contents  = <<EOF
provider "aws" {
  region              = "${local.region}"
  allowed_account_ids = ["${local.account_id}"]

  default_tags {
    tags = {
      "team-owner"   = "${local.mandatory_tags["team-owner"]}"
      "project-name" = "${local.mandatory_tags["project-name"]}"
      "app-name"     = "${local.mandatory_tags["app-name"]}"
      "repo-name"    = "${local.mandatory_tags["repo-name"]}"
      "env-type"     = "${local.mandatory_tags["env-type"]}"
    }
  }
}
EOF
}

# Plain S3 backend: the bucket is owned by the account baseline and is never created or
# tagged here. Its name comes from TG_STATE_BUCKET (no default).
generate "backend" {
  path      = "backend.tf"
  if_exists = "overwrite_terragrunt"
  contents  = <<EOF
terraform {
  backend "s3" {
    bucket = "${local.checked_state_bucket}"
    # Forward slashes on every OS: on Windows path_relative_to_include() returns backslashes.
    key          = "over-engineered-simple-calculator-sls-version/${replace(path_relative_to_include(), "\\", "/")}/terraform.tfstate"
    region       = "${local.region}"
    encrypt      = true
    use_lockfile = true
  }
}
EOF
}

# Naming inputs shared by every unit (merged with the unit and common inputs).
inputs = {
  context            = local.context
  region_code        = local.region_code
  env_type           = local.env
  protection_profile = local.protection_profile
}
